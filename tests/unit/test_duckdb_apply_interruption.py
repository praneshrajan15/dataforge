"""A committed DuckDB repair must not lose its applied journal event.

CSV apply holds a pending-write marker from before mutation until the applied
journal event is confirmed. DuckDB repair previously committed, then appended
that event, with no marker. A crash in that gap left a mutated relation,
``applied=false``, and nothing for recovery to hold.

The required observation is: crash after commit cannot leave a mutated relation
with ``applied=false`` and no pending marker. Recovery stays fail-closed and
must not destroy a later independent change.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dataforge.detectors.base import Schema
from dataforge.repairers.base import ProposedFix
from dataforge.stores.base import TableStoreError
from dataforge.stores.duckdb import DuckDBStore
from dataforge.transactions.files import SourceLockError, lock_path_for
from dataforge.transactions.log import find_transaction_log, load_transaction
from dataforge.transactions.pending import observe_pending
from dataforge.transactions.revert import TransactionRevertError, revert_transaction
from dataforge.transactions.txn import CellFix

pytest.importorskip("duckdb")

_SCHEMA = Schema(
    columns={"id": "int", "state": "str", "city": "str"},
    functional_dependencies=[],
)


def _write_database(database: Path) -> None:
    import duckdb

    with duckdb.connect(str(database)) as connection:
        connection.execute("CREATE TABLE items(id INTEGER, state VARCHAR, city VARCHAR)")
        connection.execute("INSERT INTO items VALUES (1,'MA','boston'),(2,'MA','bostonn')")


def _city(database: Path, row_id: int) -> str:
    import duckdb

    with duckdb.connect(str(database), read_only=True) as connection:
        value = connection.execute("SELECT city FROM items WHERE id = ?", [row_id]).fetchone()
    assert value is not None
    return str(value[0])


def _store(database: Path) -> DuckDBStore:
    return DuckDBStore(
        database_path=database,
        relation="items",
        row_identity_columns=("id",),
    )


def _fix() -> ProposedFix:
    return ProposedFix(
        fix=CellFix(
            row=1,
            column="city",
            old_value="bostonn",
            new_value="boston",
            detector_id="fd_violation",
        ),
        reason="declared dependency state -> city",
        confidence=1.0,
        provenance="deterministic",
    )


def _apply(database: Path, state_root: Path) -> str:
    store = _store(database)
    plan = store.build_patch_plan([_fix()], schema=_SCHEMA, safety_verdict="allow")
    receipt = store.apply_patch_plan(plan, state_root=state_root)
    return receipt.txn_id


def _interrupt_after_commit(database: Path, state_root: Path) -> None:
    import dataforge.stores.duckdb as duckdb_store

    def crash_before_applied_event(*args: object, **kwargs: object) -> None:
        os._exit(88)

    duckdb_store.append_applied_event = crash_before_applied_event  # type: ignore[method-assign]
    _apply(database, state_root)
    raise AssertionError("apply returned after the simulated crash")


def _pending_markers(database: Path) -> list[Path]:
    locks = database.parent / ".dataforge" / "locks"
    if not locks.is_dir():
        return []
    return sorted(locks.glob("*.pending"))


def test_successful_apply_clears_the_pending_marker(tmp_path: Path) -> None:
    database = tmp_path / "warehouse.duckdb"
    _write_database(database)

    txn_id = _apply(database, tmp_path)

    log_path = find_transaction_log(txn_id, search_root=tmp_path)
    assert load_transaction(log_path).applied is True
    assert _city(database, 2) == "boston"
    assert _pending_markers(database) == []
    assert list((tmp_path / ".dataforge" / "locks").glob("*.relation.pending")) == []
    assert observe_pending(txn_id, log_path)["state"] == "no_pending_record"


def test_crash_after_commit_leaves_a_pending_marker(tmp_path: Path) -> None:
    database = tmp_path / "warehouse.duckdb"
    _write_database(database)

    proc = subprocess.run(
        [sys.executable, __file__, str(database), str(tmp_path)],
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 88

    (log_path,) = (tmp_path / ".dataforge" / "transactions").glob("*.jsonl")
    transaction = load_transaction(log_path)
    markers = _pending_markers(database)

    assert _city(database, 2) == "boston", "independent reader must see the committed write"
    assert transaction.applied is False
    assert transaction.post_sha256 is None
    assert markers, (
        "crash after commit left a mutated relation with applied=false and no pending marker"
    )
    marker = lock_path_for(database).with_suffix(".pending")
    assert marker in markers
    intent = json.loads(marker.read_bytes())
    assert intent["identity"] == transaction.txn_id
    assert intent["effect"] == "apply"

    recovery = observe_pending(transaction.txn_id, log_path)
    assert recovery["state"] == "unconfirmed"
    assert recovery["observed"] == "intended"

    audit = subprocess.run(
        [
            sys.executable,
            "-m",
            "dataforge",
            "audit",
            transaction.txn_id,
            "--search-root",
            str(tmp_path),
            "--recovery",
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
    )
    assert audit.returncode == 2, audit.stderr
    report = json.loads(audit.stdout)["recovery"]
    assert report["state"] == "unconfirmed"
    assert report["observed"] == "intended"

    with pytest.raises((TableStoreError, SourceLockError), match="Unconfirmed"):
        _apply(database, tmp_path)
    assert _city(database, 2) == "boston"

    with pytest.raises((TransactionRevertError, TableStoreError, SourceLockError)):
        revert_transaction(transaction.txn_id, search_root=tmp_path)
    assert _city(database, 2) == "boston"
    assert load_transaction(log_path).applied is False
    assert marker.exists()


def test_interrupted_apply_does_not_destroy_a_later_independent_change(tmp_path: Path) -> None:
    database = tmp_path / "warehouse.duckdb"
    _write_database(database)

    proc = subprocess.run(
        [sys.executable, __file__, str(database), str(tmp_path)],
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 88
    (log_path,) = (tmp_path / ".dataforge" / "transactions").glob("*.jsonl")
    transaction = load_transaction(log_path)

    import duckdb

    with duckdb.connect(str(database)) as connection:
        connection.execute("UPDATE items SET city='cambridge' WHERE id=2")
    assert _city(database, 2) == "cambridge"

    recovery = observe_pending(transaction.txn_id, log_path)
    assert recovery["state"] == "unconfirmed"
    assert recovery["observed"] == "diverged"

    with pytest.raises((TransactionRevertError, TableStoreError, SourceLockError)):
        revert_transaction(transaction.txn_id, search_root=tmp_path)
    assert _city(database, 2) == "cambridge"
    assert _pending_markers(database)


def test_recovery_observation_maps_driver_errors_to_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "warehouse.duckdb"
    _write_database(database)
    proc = subprocess.run(
        [sys.executable, __file__, str(database), str(tmp_path)],
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 88
    (log_path,) = (tmp_path / ".dataforge" / "transactions").glob("*.jsonl")
    transaction = load_transaction(log_path)

    import duckdb

    def boom(self: DuckDBStore, *, read_only: bool) -> object:
        raise duckdb.Error("driver failed")

    monkeypatch.setattr(DuckDBStore, "_connect", boom)
    recovery = observe_pending(transaction.txn_id, log_path)
    assert recovery["state"] == "unknown"


def test_leftover_journal_sidecar_does_not_block_revert(tmp_path: Path) -> None:
    database = tmp_path / "warehouse.duckdb"
    _write_database(database)
    txn_id = _apply(database, tmp_path)
    log_path = find_transaction_log(txn_id, search_root=tmp_path)
    sidecar = tmp_path / ".dataforge" / "locks" / f"{txn_id}.relation.pending"
    sidecar.write_bytes(
        json.dumps({"identity": txn_id, "kind": "duckdb_relation"}, sort_keys=True).encode()
    )
    lock_path_for(database).with_suffix(".pending").unlink(missing_ok=True)

    from dataforge.stores.revert import revert_table_store_transaction

    revert_table_store_transaction(log_path)
    assert _city(database, 2) == "bostonn"
    assert not sidecar.exists()
    assert _pending_markers(database) == []


def test_split_root_torn_journal_still_finds_the_pending_marker(tmp_path: Path) -> None:
    database_dir = tmp_path / "warehouse"
    state_root = tmp_path / "state"
    database_dir.mkdir()
    state_root.mkdir()
    database = database_dir / "warehouse.duckdb"
    _write_database(database)

    proc = subprocess.run(
        [sys.executable, __file__, str(database), str(state_root)],
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 88
    (log_path,) = (state_root / ".dataforge" / "transactions").glob("*.jsonl")
    txn_id = log_path.stem
    with log_path.open("ab") as out:
        out.write(b'{"torn":')

    recovery = observe_pending(txn_id, log_path)
    assert recovery["state"] == "unconfirmed"
    assert recovery["observed"] == "intended"
    assert _city(database, 2) == "boston"
    assert (state_root / ".dataforge" / "locks" / f"{txn_id}.relation.pending").is_file()


if __name__ == "__main__":
    _interrupt_after_commit(Path(sys.argv[1]), Path(sys.argv[2]))
