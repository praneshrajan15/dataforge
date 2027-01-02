"""File intent and observation. Callers own the stable target lock throughout."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from dataforge.transactions.files import (
    check_replacement,
    fsync_parent_directory,
    lock_path_for,
    private_file_opener,
)
from dataforge.transactions.log import sha256_bytes, sha256_file, verify_transaction_log


@contextmanager
def pending_write(
    target: Path,
    identity: str,
    effect: str,
    before: bytes,
    after: bytes,
    journal: Path,
    *,
    precondition: Callable[[], None] | None = None,
) -> Iterator[None]:
    """Keep an exclusive hold across replacement, independent readback and acknowledgement."""
    marker = lock_path_for(target).with_suffix(".pending")
    if target != target.resolve() or target.stat().st_nlink != 1 or not target.is_file():
        raise ValueError("Expected a single, resolved regular file.")
    if journal != journal.resolve():
        raise ValueError("Unexpected journal link.")
    stat = target.stat()
    head = (
        verify_transaction_log(identity, log_path=journal).head_sha256
        if effect in {"apply", "revert"}
        else None
    )
    entry = {
        "version": 1,
        "identity": identity,
        "effect": effect,
        "target": target.name,
        "before": sha256_bytes(before),
        "intended": sha256_bytes(after),
        "journal_sha256": sha256_file(journal),
        "head_sha256": head,
    }
    # Sync the target directory and newly created metadata directories too.
    for child in [journal.parent, marker.parent, marker.parent.parent]:
        fsync_parent_directory(child)
    intent = json.dumps(entry, sort_keys=True).encode()
    with open(marker, "xb", opener=private_file_opener) as out:
        out.write(intent)
        out.flush()
        os.fsync(out.fileno())
    fsync_parent_directory(marker)

    def validate(destination: Path) -> None:
        if marker.is_symlink() or marker.read_bytes() != intent:
            raise OSError("Operation record changed before replacement.")
        if destination == journal and effect in {"apply-batch", "undo-batch"}:
            if target.read_bytes() != after or sha256_file(journal) != entry["journal_sha256"]:
                raise OSError("Changed state before batch acknowledgement.")
            return
        if precondition is not None:
            precondition()
        now = target.stat()
        if (
            destination != target
            or target.resolve() != target
            or now.st_nlink != 1
            or not os.path.samestat(stat, now)
            or stat.st_ctime_ns != now.st_ctime_ns
            or target.read_bytes() != before
            or journal.resolve() != journal
            or sha256_file(journal) != entry["journal_sha256"]
        ):
            raise OSError("Target or journal changed. Reconcile the pending write.")

    with check_replacement(validate):
        yield
    if target.resolve() != target or target.read_bytes() != after or marker.read_bytes() != intent:
        raise OSError("Target changed during acknowledgement. Reconcile the pending write.")
    marker.unlink()
    fsync_parent_directory(marker)


def record_pending_relation(
    database: Path,
    identity: str,
    effect: str,
    before: str,
    intended: str,
    journal: Path,
    *,
    relation: str,
    row_identity_columns: tuple[str, ...] = (),
) -> bytes:
    """Persist a DuckDB relation intent before COMMIT. Callers own the target lock."""
    marker = lock_path_for(database).with_suffix(".pending")
    journal_marker = _journal_relation_marker(journal, identity)
    marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    journal_marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if database != database.resolve() or database.stat().st_nlink != 1 or not database.is_file():
        raise ValueError("Expected a single, resolved DuckDB database file.")
    if journal != journal.resolve():
        raise ValueError("Unexpected journal link.")
    head = (
        verify_transaction_log(identity, log_path=journal).head_sha256
        if effect in {"apply", "revert"}
        else None
    )
    entry = {
        "version": 1,
        "kind": "duckdb_relation",
        "identity": identity,
        "effect": effect,
        "target": database.name,
        "database": str(database),
        "relation": relation,
        "row_identity_columns": list(row_identity_columns),
        "before": before,
        "intended": intended,
        "journal_sha256": sha256_file(journal),
        "head_sha256": head,
    }
    for child in [journal.parent, marker.parent, marker.parent.parent, journal_marker.parent]:
        fsync_parent_directory(child)
    intent = json.dumps(entry, sort_keys=True).encode()
    if journal_marker != marker and journal_marker.exists():
        leftover = json.loads(journal_marker.read_bytes())
        if journal_marker.is_symlink() or leftover.get("identity") != identity or marker.exists():
            raise OSError("A journal pending marker already exists. Reconcile before writing.")
        journal_marker.unlink()
        fsync_parent_directory(journal_marker)
    with open(marker, "xb", opener=private_file_opener) as out:
        out.write(intent)
        out.flush()
        os.fsync(out.fileno())
    fsync_parent_directory(marker)
    if journal_marker != marker:
        with open(journal_marker, "xb", opener=private_file_opener) as out:
            out.write(intent)
            out.flush()
            os.fsync(out.fileno())
        fsync_parent_directory(journal_marker)
    return intent


def _journal_relation_marker(journal: Path, identity: str) -> Path:
    """Sidecar beside the journal so recovery can find a DuckDB intent after a torn log."""
    return journal.parent.parent / "locks" / f"{identity}.relation.pending"


def clear_pending_relation(database: Path, intent: bytes, journal: Path | None = None) -> None:
    """Drop the DuckDB pending marker only after independent readback and journal acknowledgement."""
    marker = lock_path_for(database).with_suffix(".pending")
    journal_marker = (
        _journal_relation_marker(journal, json.loads(intent)["identity"])
        if journal is not None
        else None
    )
    if marker.is_symlink() or marker.read_bytes() != intent:
        raise OSError("Target changed during acknowledgement. Reconcile the pending write.")
    if journal_marker is not None and journal_marker != marker and journal_marker.exists():
        if journal_marker.is_symlink() or journal_marker.read_bytes() != intent:
            raise OSError("Target changed during acknowledgement. Reconcile the pending write.")
        journal_marker.unlink()
        fsync_parent_directory(journal_marker)
    marker.unlink()
    fsync_parent_directory(marker)


def _observed_digest(digest: str | None, entry: dict[str, object]) -> str:
    if digest is None:
        return "missing"
    if digest == entry["before"]:
        return "before"
    if digest == entry["intended"]:
        return "intended"
    return "diverged"


def _observe_duckdb_marker(
    identity: str, journal: Path, marker: Path, entry: dict[str, object]
) -> dict[str, object]:
    database = Path(str(entry["database"]))
    if (
        not database.is_absolute()
        or database.resolve() != database
        or entry.get("kind") != "duckdb_relation"
        or entry.get("identity") != identity
        or marker
        not in {
            lock_path_for(database).with_suffix(".pending"),
            _journal_relation_marker(journal, identity),
        }
    ):
        return {"state": "unknown"}
    digest: str | None
    if not database.is_file():
        digest = None
    else:
        from dataforge.stores.base import TableStoreError
        from dataforge.stores.duckdb import DuckDBStore

        try:
            import duckdb
        except ImportError:
            return {"state": "unknown"}
        columns = entry.get("row_identity_columns", [])
        if not isinstance(columns, list) or not all(isinstance(column, str) for column in columns):
            return {"state": "unknown"}
        try:
            store = DuckDBStore(
                database_path=database,
                relation=str(entry["relation"]),
                row_identity_columns=tuple(columns),
            )
            with store._connect(read_only=True) as connection:
                digest = store._post_state_sha256(store._relation_rows(connection))
        except (TableStoreError, duckdb.Error, OSError, KeyError, TypeError, ValueError):
            return {"state": "unknown"}
    return {
        "state": "unconfirmed",
        "observed": _observed_digest(digest, entry),
        "observed_sha256": digest,
        "intent": entry,
    }


def _scan_pending_markers(
    directory: Path, identity: str, journal: Path, *, journal_root: Path
) -> dict[str, object] | None:
    if not directory.is_dir():
        return None
    if directory.resolve() != directory:
        return {"state": "unknown"}
    for marker in directory.glob("*.pending"):
        try:
            if marker.is_symlink():
                return {"state": "unknown"}
            entry = json.loads(marker.read_bytes())
            if entry["identity"] != identity:
                continue
            if entry.get("kind") == "duckdb_relation":
                return _observe_duckdb_marker(identity, journal, marker, entry)
            target = journal_root / entry["target"]
            if (
                target.parent != journal_root
                or target.resolve() != target
                or lock_path_for(target).with_suffix(".pending") != marker
            ):
                return {"state": "unknown"}
            digest = sha256_file(target) if target.is_file() else None
            return {
                "state": "unconfirmed",
                "observed": _observed_digest(digest, entry),
                "observed_sha256": digest,
                "intent": entry,
            }
        except (OSError, KeyError, ValueError, TypeError):
            return {"state": "unknown"}
    return None


def observe_pending(identity: str, journal: Path) -> dict[str, object]:
    """Inspect sidecars independently of a possibly torn terminal event. Never infer success."""
    root = journal.parent.parent.parent
    directory = root / ".dataforge" / "locks"
    if (
        journal.name != f"{identity}.jsonl"
        or journal.parent != root / ".dataforge" / "transactions"
    ):
        return {"state": "unknown"}
    if directory.exists() and directory.resolve() != directory:
        return {"state": "unknown"}
    found = _scan_pending_markers(directory, identity, journal, journal_root=root)
    if found is not None:
        return found
    try:
        from dataforge.transactions.log import TransactionLogError, load_transaction

        transaction = load_transaction(journal)
    except (OSError, ValueError, TypeError, TransactionLogError):
        return {"state": "unknown"}
    if transaction.source_kind != "table_store" or transaction.backend != "duckdb":
        return {"state": "no_pending_record"}
    try:
        from dataforge.stores.base import TableStoreError
        from dataforge.stores.duckdb import load_duckdb_transaction

        store, _ = load_duckdb_transaction(journal)
    except (OSError, ValueError, TypeError, TableStoreError):
        return {"state": "unknown"}
    duckdb_directory = store.database_path.parent / ".dataforge" / "locks"
    found = _scan_pending_markers(
        duckdb_directory, identity, journal, journal_root=store.database_path.parent
    )
    if found is not None:
        return found
    return {"state": "no_pending_record"}
