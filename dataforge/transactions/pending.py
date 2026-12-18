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


def observe_pending(identity: str, journal: Path) -> dict[str, object]:
    """Inspect sidecars independently of a possibly torn terminal event. Never infer success."""
    root = journal.parent.parent.parent
    directory = root / ".dataforge" / "locks"
    if (
        journal.name != f"{identity}.jsonl"
        or journal.parent != root / ".dataforge" / "transactions"
    ):
        return {"state": "unknown"}
    if directory.resolve() != directory:
        return {"state": "unknown"}
    for marker in directory.glob("*.pending"):
        try:
            if marker.is_symlink():
                return {"state": "unknown"}
            entry = json.loads(marker.read_bytes())
            if entry["identity"] != identity:
                continue
            target = root / entry["target"]
            if (
                target.parent != root
                or target.resolve() != target
                or lock_path_for(target).with_suffix(".pending") != marker
            ):
                return {"state": "unknown"}
            digest = sha256_file(target) if target.is_file() else None
            observed = (
                "missing"
                if digest is None
                else "before"
                if digest == entry["before"]
                else "intended"
                if digest == entry["intended"]
                else "diverged"
            )
            return {
                "state": "unconfirmed",
                "observed": observed,
                "observed_sha256": digest,
                "intent": entry,
            }
        except (OSError, KeyError, ValueError, TypeError):
            return {"state": "unknown"}
    return {"state": "no_pending_record"}
