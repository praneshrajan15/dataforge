"""Use a separate process so finally blocks cannot simulate successful recovery."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dataforge.approved_batch import ApprovedBatch, execute_approved_batch, record_approval
from dataforge.transactions.log import sha256_file
from dataforge.transactions.revert import TransactionRevertError, revert_transaction
from test_boundary import SOURCE, change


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
    log, = (tmp_path / ".dataforge/transactions").glob("*.jsonl")
    sidecar, = (tmp_path / ".dataforge/locks").glob("*.pending")
    assert sidecar.stat().st_mode & 0o077 == 0
    observed = path.read_bytes()
    expected = "before" if point in ("before", "sync") else "intended"
    assert observed == (SOURCE if expected == "before" else SOURCE.replace(b"10", b"15"))
    for outcome in [expected, "diverged"]:
        if outcome == "diverged":
            path.write_bytes(observed + b"04,90\n")
        audit = subprocess.run(["dataforge", "audit", log.stem, "--recovery", "--json"],
                               cwd=tmp_path, capture_output=True)
        assert audit.returncode == 2, audit
        info = json.loads(audit.stdout)["recovery"]
        assert info["state"] == "unconfirmed" and info["observed"] == outcome
        assert info["observed_sha256"] == sha256_file(path)
        with pytest.raises(RuntimeError, match="Unconfirmed"):
            change(path, "16")
        batch = ApprovedBatch(backend="csv", target=str(path), source_sha256=sha256_file(path),
                              edits=({"column": "score", "old_value": "20",
                                      "new_value": "21", "row": 1},))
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


if __name__ == "__main__":
    interrupt(Path(sys.argv[1]), sys.argv[2])
