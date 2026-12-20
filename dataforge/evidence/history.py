"""Follow a single steward-controlled CSV receipt chain, including earlier amendments."""

from __future__ import annotations

from pathlib import Path

from dataforge.approved_batch import _EVIDENCE_PREFIX, _read_record
from dataforge.evidence.authority import Record, digest, read, require
from dataforge.transactions.log import sha256_file
from dataforge.transactions.strict_json import decode


def state(target: Path) -> Path:
    """Use only a private, unredirected journal beside a singly linked target."""
    root = target.parent / ".evidence-state"
    if (
        target.resolve() != target
        or target.suffix.lower() != ".csv"
        or not target.is_file()
        or target.stat().st_nlink != 1
        or root.resolve() != root
        or (root / "approved-batches").is_symlink()
    ):
        raise ValueError("Require the original single-link CSV and local evidence state.")
    return root


def ancestry(
    target: Path,
    previous: Record | None,
    *,
    pending: str | None = None,
    grant: Record | None = None,
) -> set[tuple[int | None, str]]:
    """Check predecessor heads, protect earlier changes and reject disconnected history."""
    directory = state(target) / "approved-batches"
    active: dict[str, Record] = {}
    touched: set[tuple[int | None, str]] = set()
    for position, path in enumerate(directory.glob("*.json")):
        require(position < 256, "Journal limit. Reconcile before starting a new installation.")
        batch, record = _read_record(path, path.stem)
        if batch.target != str(target) or record["status"] == "reverted":
            continue
        if record["status"] == "approved" or (
            path.stem == pending and record["status"] == "apply_pending"
        ):
            continue
        require(record["status"] == "applied", "Unconfirmed predecessor. Reconcile before writing.")
        auth = record.get("source_authorization")
        if not isinstance(auth, dict) or batch.review_id != _EVIDENCE_PREFIX + str(
            auth.get("plan_sha256")
        ):
            raise ValueError("Unknown authority in evidence state.")
        active[path.stem] = {
            "before": batch.source_sha256,
            "after": record.get("after_sha256"),
            "head": sha256_file(path),
            "parent": decode(auth["previous"]),
            "edition": int(auth["edition"]),
            "reader": auth["reader"],
            "root": auth["root"],
            "as_of": int(auth["as_of"]),
        }
        touched.update((edit.row, edit.column) for edit in batch.edits)
    version = digest(read(target))
    newer = grant
    while previous is not None:
        entry = active.pop(previous["txn_id"], None)
        if not entry or entry["head"] != previous["head"] or entry["after"] != version:
            raise ValueError("Stale predecessor or intervening edit.")
        if newer is not None:
            require(
                newer["edition"] > entry["edition"]
                and newer["as_of"] >= entry["as_of"]
                and newer["reader"] == entry["reader"]
                and newer["root"] == entry["root"],
                "Expected a later edition for this reader and trust pin.",
            )
        newer = entry
        version, previous = entry["before"], entry["parent"]
    require(not active, "Supply the latest verified predecessor and its head.")
    return touched
