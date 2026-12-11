"""Replay a source-authorized invoice repair on independently provided CSV bytes."""

from __future__ import annotations

import csv
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from dataforge.approved_batch import _csv_after_edits
from dataforge.invoice_reconciliation import (
    _DIGEST,
    _KEYS,
    InvoiceKey,
    _check_target_scope,
    _derive_edits,
    _rows,
    _sha,
    _unique_object,
)


class InvoiceRepairProof(BaseModel):
    """Commit to the amounts and file snapshots a proof recipient will replay."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal["invoice_repair_proof_v1"] = "invoice_repair_proof_v1"
    issuer: str = Field(min_length=1)
    edition: str = Field(min_length=1)
    issuer_sha256: str = Field(pattern=_DIGEST)
    before_sha256: str = Field(pattern=_DIGEST)
    result_sha256: str = Field(pattern=_DIGEST)
    keys: tuple[InvoiceKey, ...] = Field(min_length=1)


def verify_invoice_repair_proof(
    receipt: bytes,
    *,
    before: bytes,
    result: bytes,
    issuer_export: bytes,
    expected_issuer_sha256: str,
) -> InvoiceRepairProof:
    """Verify a repair against an independently trusted issuer digest and original CSV.

    Raises:
        ValueError: If the evidence or exact replay disagrees with the receipt.
    """
    saved = json.loads(receipt, object_pairs_hook=_unique_object)
    if not isinstance(saved, dict) or saved.get("status") != "applied":
        raise ValueError("Provide the receipt from a completed invoice repair.")
    proof = InvoiceRepairProof.model_validate(saved.get("invoice_proof"))
    if (
        proof.issuer_sha256 != expected_issuer_sha256
        or _sha(issuer_export) != expected_issuer_sha256
    ):
        raise ValueError("The issuer export does not match the independently authorized digest.")
    if _sha(before) != proof.before_sha256 or _sha(result) != proof.result_sha256:
        raise ValueError("A CSV snapshot does not match the invoice proof.")
    try:
        rows = _rows(before, (*_KEYS, "amount"), "Original invoice CSV")
        for row in rows:
            _check_target_scope(row, issuer=proof.issuer, edition=proof.edition)
        edits, keys = _derive_edits(issuer_export, rows, issuer=proof.issuer, edition=proof.edition)
        expected = _csv_after_edits(
            before, edits, expected_sha256=proof.before_sha256, preserve_fields=True
        )
    except csv.Error as exc:
        raise ValueError("The invoice evidence contains invalid CSV.") from exc
    if tuple(keys) != proof.keys or expected != result:
        raise ValueError("The result differs from the exact source-authorized repair.")
    return proof
