"""Use a separate process so finally blocks cannot simulate successful recovery."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_boundary import SOURCE, change

from dataforge.approved_batch import ApprovedBatch, execute_approved_batch, record_approval
from dataforge.transactions.log import sha256_file
from dataforge.transactions.revert import TransactionRevertError, revert_transaction


def interrupt(path, point):
    import dataforge.engine.repair as repair

    original = repair.append_applied_event
    write = repair._atomic_write_bytes

    def save(target, payload):
        if point == "before":
            os._exit(88)
        if point == "sync":
            os.fsync = lambda fd: (_ for _ in ()).throw(OSError("sync failed"))
        write(target, payload)
        if point == "after":
            os._exit(88)

    def append(log, *args, **kwargs):
        if point == "torn":
            with log.open("ab") as out:
                out.write(b'{"torn":')
        else:
            original(log, *args, **kwargs)
        os._exit(88)

    repair._atomic_write_bytes = save
    repair.append_applied_event = append
    try:
        change(path)
    except OSError as exc:
        assert point == "sync" and "sync failed" in str(exc)
        os._exit(88)


@pytest.mark.parametrize("point", ["before", "after", "sync", "torn", "lost"])
def test_process_loss(tmp_path, point):
    path = tmp_path / "target.csv"
    path.write_bytes(SOURCE)
    proc = subprocess.run([sys.executable, __file__, path, point], cwd=tmp_path)
    assert proc.returncode == 88
    (log,) = (tmp_path / ".dataforge/transactions").glob("*.jsonl")
    (sidecar,) = (tmp_path / ".dataforge/locks").glob("*.pending")
    assert sidecar.stat().st_mode & 0o077 == 0
    observed = path.read_bytes()
    expected = "before" if point in ("before", "sync") else "intended"
    assert observed == (SOURCE if expected == "before" else SOURCE.replace(b"10", b"15"))
    for outcome in [expected, "diverged"]:
        if outcome == "diverged":
            path.write_bytes(observed + b"04,90\n")
        audit = subprocess.run(
            ["dataforge", "audit", log.stem, "--recovery", "--json"],
            cwd=tmp_path,
            capture_output=True,
        )
        assert audit.returncode == 2, audit
        info = json.loads(audit.stdout)["recovery"]
        assert info["state"] == "unconfirmed" and info["observed"] == outcome
        assert info["observed_sha256"] == sha256_file(path)
        with pytest.raises(RuntimeError, match="Unconfirmed"):
            change(path, "16")
        batch = ApprovedBatch(
            backend="csv",
            target=str(path),
            source_sha256=sha256_file(path),
            edits=({"column": "score", "old_value": "20", "new_value": "21", "row": 1},),
        )
        record_approval(batch, batch.sha256(), state_root=tmp_path)
        with pytest.raises(RuntimeError, match="Unconfirmed"):
            execute_approved_batch(batch.sha256(), state_root=tmp_path)
        assert info["observed_sha256"] == sha256_file(path)
    assert sidecar.exists()


def test_precision_and_later_edit(tmp_path):
    original = b'id,score\n"001\r\nZ",10\n000000000000000001,20\n"2,3",1.20000000000000000001\n'
    path = tmp_path / "amount.csv"
    path.write_bytes(original)
    result = change(path)
    assert result.applied
    assert path.read_bytes() == original.replace(b",10\n", b",15\n")
    later = path.read_bytes().replace(b",20", b",21")
    path.write_bytes(later)
    with pytest.raises(TransactionRevertError):
        revert_transaction(result.txn_id, search_root=tmp_path)
    assert path.read_bytes() == later


@pytest.mark.parametrize("suffix", [".jsonl", ".ndjson", ".parquet"])
def test_inspect_only(tmp_path, suffix):
    from dataforge.engine.repair import TransactionApplyError, _csv_bytes_after_fixes
    from dataforge.table import read_table

    target = tmp_path / ("input" + suffix)
    if suffix == ".parquet":
        import pyarrow as pa
        import pyarrow.parquet as pq

        pq.write_table(pa.table({"id": ["001"], "score": [10]}), target)
    else:
        target.write_bytes(b'{"id":"001","score":10}\n')
    original = target.read_bytes()
    assert len(read_table(target).index) == 1
    with pytest.raises(TransactionApplyError, match="inspection-only"):
        _csv_bytes_after_fixes(target, [])
    assert target.read_bytes() == original


def test_external_edit_while_temp_file_syncs(tmp_path, monkeypatch):
    import dataforge.transactions.files as files

    path = tmp_path / "scores.csv"
    path.write_bytes(SOURCE)
    late = SOURCE.replace(b"30", b"31")
    preserve = files._preserve_access

    def competing_edit(target, fd):
        preserve(target, fd)
        if target == path:
            target.write_bytes(late)

    monkeypatch.setattr(files, "_preserve_access", competing_edit)
    with pytest.raises(OSError, match="Target or journal changed"):
        change(path)
    assert path.read_bytes() == late


def test_receipt_uses_locked_bytes(tmp_path, monkeypatch):
    import contextlib

    import dataforge.engine.repair as engine
    from dataforge.cli.emit import attest_result
    from dataforge.transactions.log import sha256_bytes

    path = tmp_path / "scores.csv"
    path.write_bytes(SOURCE)
    actual_lock = engine.source_path_lock

    @contextlib.contextmanager
    def edit_after_unlock(target):
        with actual_lock(target):
            yield
        target.write_bytes(SOURCE.replace(b"30", b"31"))

    monkeypatch.setattr(engine, "source_path_lock", edit_after_unlock)
    receipt = change(path)
    assert receipt.post_sha256 == sha256_bytes(SOURCE.replace(b"10", b"15"))
    assert receipt.post_sha256 != sha256_file(path)
    from types import SimpleNamespace

    result = SimpleNamespace(receipt=receipt)
    assert "attestation_unavailable" in attest_result(result, source_path=path, schema_path=None)


def test_revert_acknowledgement_loss(tmp_path, monkeypatch):
    path = tmp_path / "scores.csv"
    path.write_bytes(SOURCE)
    receipt = change(path)

    def fail(*args):
        raise OSError("revert interrupted")

    monkeypatch.setattr("dataforge.transactions.revert.append_reverted_event", fail)
    with pytest.raises(OSError, match="revert interrupted"):
        revert_transaction(receipt.txn_id, search_root=tmp_path)
    assert path.read_bytes() == SOURCE
    audit = subprocess.run(
        ["dataforge", "audit", receipt.txn_id, "--recovery", "--json"],
        cwd=tmp_path,
        capture_output=True,
    )
    assert audit.returncode == 2
    report = json.loads(audit.stdout)["recovery"]
    assert report["observed"] == "intended" and report["intent"]["effect"] == "revert"
    assert report["intent"]["head_sha256"]
    with pytest.raises(RuntimeError, match="Unconfirmed"):
        change(path)


@pytest.mark.parametrize("undo", [False, True])
def test_batch_readback_always_required(tmp_path, monkeypatch, undo):
    from dataforge import approved_batch
    from dataforge.approved_batch import BatchOutcomeUnknownError, inspect_csv_batch

    path = tmp_path / "scores.csv"
    path.write_bytes(SOURCE)
    batch = ApprovedBatch(
        backend="csv",
        target=str(path),
        source_sha256=sha256_file(path),
        edits=({"column": "score", "old_value": "20", "new_value": "21", "row": 1},),
    )
    record_approval(batch, batch.sha256(), state_root=tmp_path)
    if undo:
        assert execute_approved_batch(batch.sha256(), state_root=tmp_path) == "applied"
    write = approved_batch.atomic_write_bytes

    def interfere(destination, payload):
        write(destination, payload)
        if destination == path:
            path.write_bytes(payload + b"04,40\n")

    monkeypatch.setattr(approved_batch, "atomic_write_bytes", interfere)
    with pytest.raises(BatchOutcomeUnknownError):
        execute_approved_batch(batch.sha256(), state_root=tmp_path, undo=undo)
    assert inspect_csv_batch(batch.sha256(), state_root=tmp_path)["status"] == "unresolved"
    assert path.read_bytes().endswith(b"04,40\n")


if __name__ == "__main__":
    interrupt(Path(sys.argv[1]), sys.argv[2])
