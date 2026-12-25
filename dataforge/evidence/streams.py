"""Revocable learning from confirmed dispatch receipts under a steward-owned policy."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dataforge.evidence import forks
from dataforge.evidence.authority import (
    HEX,
    NAME,
    Record,
    digest,
    fields,
    matches,
    read,
    require,
    tick,
    wire,
)
from dataforge.evidence.effect import _bound_record
from dataforge.evidence.history import ancestry, state
from dataforge.transactions.files import atomic_write_bytes, source_path_lock
from dataforge.transactions.log import sha256_file
from dataforge.transactions.strict_json import decode


def active(permit: Record) -> Record:
    """Recheck live ceilings. The separate per-export grant still controls every operation."""
    link = permit["stream"]
    fields(link, "policy business workflow revision event release")
    require(isinstance(link["policy"], str), "Missing standing policy.")
    path = Path(link["policy"])
    require(path.suffix == ".json", "Expected an absolute policy JSON path.")
    policy: Record = decode(read(path))
    fields(
        policy,
        "business workflow revision root reader columns learn inspect effects expires retain",
    )
    for key in ("business", "workflow"):
        require(matches(link[key], NAME) and link[key] == policy[key], "Wrong stream scope.")
    require(
        matches(link["event"], NAME)
        and tick(link["release"]) >= permit["as_of"]
        and tick(link["revision"]) == tick(policy["revision"])
        and permit["root"] == policy["root"]
        and permit["reader"] == policy["reader"]
        and isinstance(policy["columns"], list)
        and permit["column"] in policy["columns"]
        and permit["expires"] <= tick(policy["expires"])
        and type(policy["learn"]) is bool
        and policy["inspect"] is True
        and isinstance(policy["effects"], list)
        and set(permit["effects"]) <= set(policy["effects"])
        and tick(policy["retain"]) <= 256,
        "Expired, revoked or out-of-scope standing permission.",
    )
    return policy


def _ledger(permit: Record) -> Path:
    return Path(permit["stream"]["policy"]).with_suffix(".receipts")


@contextmanager
def guard(permit: Record) -> Iterator[None]:
    """Serialize purchases and confirmations with cooperating steward updates."""
    if "stream" in permit:
        active(permit)
        with source_path_lock(_ledger(permit)):
            active(permit)
            yield
    else:
        yield


def _entries(permit: Record) -> list[Record]:
    ledger: list[Record] = decode(read(_ledger(permit)))
    require(isinstance(ledger, list) and len(ledger) <= 256, "Invalid stream ledger.")
    for item in ledger:
        fields(item, "event edition target release scope grant receipt")
        require(
            matches(item["event"], NAME)
            and isinstance(item["target"], str)
            and matches(item["scope"], HEX)
            and matches(item["grant"], HEX)
            and tick(item["edition"]) >= 0
            and tick(item["release"]) >= 0,
            "Invalid event record.",
        )
    require(
        len({item["event"] for item in ledger}) == len(ledger)
        and all(a["edition"] < b["edition"] for a, b in zip(ledger, ledger[1:], strict=False)),
        "Duplicate or reordered events.",
    )
    return ledger


def scope(permit: Record) -> str:
    """Bind only an opaque enrollment identity to a receipt."""
    link = permit["stream"]
    return digest(
        wire(
            [link["business"], link["workflow"], link["revision"], permit["reader"], permit["root"]]
        )
    )


def reserve(permit: Record) -> None:
    """A second filename, changed grant or interrupted request never reopens an event."""
    if "stream" not in permit:
        return
    link = permit["stream"]
    entries = _entries(permit)
    require(
        len(entries) < 256
        and all(e["event"] != link["event"] and e["edition"] < permit["edition"] for e in entries),
        "Duplicate, stale or excess event. Reconcile the stream ledger.",
    )
    entries.append(
        {
            "event": link["event"],
            "edition": permit["edition"],
            "target": permit["target"],
            "release": link["release"],
            "scope": scope(permit),
            "grant": digest(wire(permit)),
            "receipt": None,
        }
    )
    atomic_write_bytes(_ledger(permit), wire(entries))


def confirm(permit: Record, receipt: Record | None = None) -> None:
    """Bind an applied head to its original reservation without copying any row values."""
    if "stream" not in permit:
        return
    entries = _entries(permit)
    hits = [e for e in entries if e["grant"] == digest(wire(permit))]
    require(len(hits) == 1 and hits[0]["receipt"] is None, "Missing or completed reservation.")
    entry = hits[0]
    link = permit["stream"]
    require(
        entry["target"] == permit["target"]
        and entry["edition"] == permit["edition"]
        and entry["event"] == link["event"]
        and entry["release"] == link["release"]
        and entry["scope"] == scope(permit),
        "Changed event reservation.",
    )
    if receipt is not None:
        hits[0]["receipt"] = {k: receipt[k] for k in ("txn_id", "head")}
        atomic_write_bytes(_ledger(permit), wire(entries))


def history(permit: Record) -> tuple[list[Record], list[list[Record]], set[str]]:
    """Release only active, unsuperseded observations in a bounded enrollment window."""
    policy = active(permit)
    if not policy["learn"] or not policy["retain"]:
        return [], [], set()
    entries = _entries(permit)
    binding = scope(permit)
    newer: set[tuple[str, int | None, str]] = set()
    checked: set[Path] = set()
    excluded: set[Path] = set()
    lessons: list[Record] = []
    episodes: list[list[Record]] = []
    for item in reversed(entries[-policy["retain"] :]):
        receipt = item["receipt"]
        if not receipt or item["edition"] >= permit["edition"]:
            continue
        target = Path(item["target"])
        if item["scope"] != binding:
            excluded.add(target)
        if target in excluded:
            continue
        fields(receipt, "txn_id head")
        txn = receipt["txn_id"]
        require(matches(txn, HEX), "Invalid stream transaction.")
        path = state(target) / "approved-batches" / (txn + ".json")
        batch, record = _bound_record(target, path, txn)
        if record["status"] == "reverted":
            continue
        require(
            record["status"] == "applied" and sha256_file(path) == receipt["head"],
            "Stale stream receipt.",
        )
        if target not in checked:
            ancestry(target, receipt)
            checked.add(target)
        edits = {(str(target), edit.row, edit.column) for edit in batch.edits}
        eligible = not edits & newer
        newer.update(edits)
        if not eligible or item["release"] > permit["as_of"]:
            continue
        auth = record["source_authorization"]
        if not isinstance(auth, dict):
            raise ValueError("Invalid stream authority.")
        proof = decode(auth["decisions_json"])
        require(
            proof["edition"] == item["edition"]
            and proof["search"]["stream"] == binding
            and proof["search"]["release"] == item["release"]
            and proof["search"]["grant"] == item["grant"],
            "Changed stream identity.",
        )
        if proof["search"]["learn"] and proof["column"] in policy["columns"]:
            search = proof["search"]
            lessons[:0] = search["lessons"]
            episodes.insert(0, search["chains"]["observed"])
    return lessons[-96:], episodes[-16:], forks.retired(lessons[-96:])
