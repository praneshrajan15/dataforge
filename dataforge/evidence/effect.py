"""Journal evidence-supported changes through the CSV exact-batch writer."""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dataforge.approved_batch import (
    _EVIDENCE_PREFIX,
    ApprovedBatch,
    ApprovedEdit,
    BatchOutcomeUnknownError,
    _csv_after_edits,
    _execute_csv,
    _execute_reconciled_csv,
    _read_record,
    _record_path,
    inspect_csv_batch,
)
from dataforge.evidence.authority import wire
from dataforge.evidence.discovery import plan, reconstruct
from dataforge.evidence.history import ancestry, state
from dataforge.transactions.conservation import check_csv, records
from dataforge.transactions.files import source_path_lock
from dataforge.transactions.log import sha256_bytes, sha256_file
from dataforge.transactions.strict_json import decode


def _batch(target: Path, proof: dict[str, Any]) -> ApprovedBatch:
    before = target.read_bytes()
    if proof["write"] is not True or proof["source_sha256"] != sha256_bytes(before):
        raise ValueError("Missing write permission or stale export.")
    header, *rows = records(before)
    key = header.index(proof["key_column"])
    column = header.index(proof["column"])
    edits = []
    if key == column or len(proof["decisions"]) != len(rows):
        raise ValueError("Expected one decision for each protected key.")
    for index, decision in enumerate(proof["decisions"]):
        if (
            decision["row"] != index
            or decision["key"] != rows[index][key]
            or decision["column"] != header[column]
            or decision["old"] != rows[index][column]
        ):
            raise ValueError("The decision does not address the expected original cell.")
        if decision["action"] == "repair":
            edits.append(
                ApprovedEdit(
                    row=index,
                    column=header[column],
                    old_value=decision["old"],
                    new_value=decision["new"],
                )
            )
        elif decision["action"] not in ("hold", "preserve") or decision["new"] != decision["old"]:
            raise ValueError("Invalid decision for a protected cell.")
    if not edits:
        raise ValueError("No supported change to apply.")
    batch = ApprovedBatch(
        backend="csv",
        target=str(target),
        source_sha256=proof["source_sha256"],
        review_id=_EVIDENCE_PREFIX + proof["digest"],
        edits=tuple(edits),
    )
    after = _csv_after_edits(
        before, batch.edits, expected_sha256=batch.source_sha256, preserve_fields=True
    )
    if len(after) > 2**20:
        raise ValueError("Result would exceed the recoverable snapshot limit.")
    return batch


def batch_id(target: Path, proof: dict[str, Any]) -> str:
    """Identify a planned batch for inspection even after a lost acknowledgement."""
    return _batch(target, proof).sha256()


def _bound_record(target: Path, path: Path, txn_id: str) -> tuple[ApprovedBatch, dict[str, object]]:
    batch, record = _read_record(path, txn_id)
    authority = record.get("source_authorization")
    if (
        batch.target != str(target)
        or batch.backend != "csv"
        or not isinstance(authority, dict)
        or not isinstance(authority.get("plan_sha256"), str)
        or batch.review_id != _EVIDENCE_PREFIX + str(authority.get("plan_sha256"))
    ):
        raise ValueError("This is not the evidence receipt for the requested target.")
    raw = authority.get("decisions_json")
    if not isinstance(raw, str):
        raise ValueError("Missing original evidence plan.")
    proof = decode(raw)
    if not isinstance(proof, dict) or proof.pop("digest", None) != authority["plan_sha256"]:
        raise ValueError("Incorrect evidence receipt.")
    if sha256_bytes(wire(proof)) != authority["plan_sha256"]:
        raise ValueError("The original decisions have changed.")
    return batch, record


def status(target: Path, txn_id: str) -> dict[str, Any]:
    """Compare a journal to the reader. A pending write remains unconfirmed."""
    root = state(target)
    path = _record_path(root, txn_id)
    head = sha256_file(path)
    batch, record = _bound_record(target, path, txn_id)
    observed = inspect_csv_batch(txn_id, state_root=root)
    if sha256_file(path) != head:
        raise ValueError("The evidence journal changed during inspection.")
    expected = {
        "applied": observed["intended_after_sha256"],
        "reverted": observed["before_sha256"],
    }
    phase = observed["status"]
    if phase in expected and observed["observed_sha256"] != expected[phase]:
        observed["status"] = "diverged"
    elif phase == "applied":
        original = record.get("before_bytes")
        if not isinstance(original, str):
            raise ValueError("Missing recovery bytes.")
        before = base64.b64decode(original, validate=True)
        intended = _csv_after_edits(
            before, batch.edits, expected_sha256=batch.source_sha256, preserve_fields=True
        )
        actual = target.read_bytes()
        if actual != intended or sha256_file(path) != head:
            raise ValueError("Saved batch no longer explains the reader.")
        check_csv(before, actual, batch.edits)
    authorization = record["source_authorization"]
    if not isinstance(authorization, dict):
        raise ValueError("Missing source authorization.")
    return {
        **observed,
        "plan": decode(authorization["decisions_json"]),
        "txn_id": txn_id,
        "head": head,
        "plan_sha256": batch.review_id.removeprefix(_EVIDENCE_PREFIX),
    }


def apply(target: Path, grant: Path, sources: Path, expected: str) -> dict[str, Any]:
    """Reconstruct from trusted inputs and recheck just before the guarded rename."""

    def rebuild(pending: str | None) -> dict[str, Any]:
        return reconstruct(target, grant, sources, pending=pending)

    return _commit(target, expected, rebuild)


def _commit(
    target: Path, expected: str, rebuild: Callable[[str | None], dict[str, Any]]
) -> dict[str, Any]:
    root = state(target)
    proof = rebuild(None)
    if proof["digest"] != expected:
        raise ValueError("The evidence plan changed. Review the current decisions.")
    batch = _batch(target, proof)
    txn_id = batch.sha256()

    def recheck() -> None:
        if state(target) != root or rebuild(txn_id) != proof:
            raise ValueError("Evidence, permission or target changed before replacement.")

    try:
        _, after = _execute_reconciled_csv(
            batch,
            state_root=root,
            source_authorization={
                "plan_sha256": expected,
                "decisions_json": wire(proof).decode(),
                "previous": wire(proof["previous"]).decode(),
                "edition": str(proof["edition"]),
                "as_of": str(proof["as_of"]),
                "reader": proof["reader"],
                "root": proof["root"],
                "grant_sha256": proof["grant_sha256"],
                "sources_sha256": proof["sources_sha256"],
            },
            check_source=recheck,
        )
    except BatchOutcomeUnknownError as exc:
        return {"status": "unresolved", "txn_id": txn_id, "reason": str(exc)}
    receipt = status(target, txn_id)
    if receipt["status"] != "applied" or receipt["observed_sha256"] != after:
        raise BatchOutcomeUnknownError(f"Reconcile the evidence receipt for {txn_id}.")
    return receipt


def undo(target: Path, txn_id: str, head: str) -> dict[str, Any]:
    """Restore original bytes only from the pinned, still-current applied receipt."""
    path = _record_path(state(target), txn_id)
    with source_path_lock(path):
        batch, record = _bound_record(target, path, txn_id)
        if sha256_file(path) != head or record["status"] != "applied":
            raise ValueError("An unchanged applied receipt is required for undo.")

        def latest() -> None:
            ancestry(target, {"txn_id": txn_id, "head": head})

        _execute_csv(batch, path, record, undo=True, check_source=latest)
    return status(target, txn_id)


def process(target: Path, grant: Path, sources: Path) -> dict[str, Any]:
    """Execute one standing instruction and return both decisions and observed receipt."""
    preview = plan(target, grant, sources)
    if not preview["write"]:
        held = any(d["action"] == "hold" for d in preview["decisions"])
        return {"status": "held" if held else "preserved", "plan": preview}
    receipt = apply(target, grant, sources, preview["digest"])
    return {**receipt, "plan": preview}
