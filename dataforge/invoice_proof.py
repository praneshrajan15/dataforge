"""Replay a source-authorized invoice repair on independently provided CSV bytes."""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Literal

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

if TYPE_CHECKING:
    from dataforge.invoice_evidence import InvoiceEvidenceProofData
    from dataforge.rules.engine import GuardedRule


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


def verify_invoice_evidence_proof(
    receipt: bytes,
    *,
    before: bytes,
    result: bytes,
    issuer_export: bytes,
    expected_issuer_sha256: str,
    held: bytes | None = None,
    supplemental_exports: Mapping[str, bytes] | None = None,
    expected_supplemental_sha256: Mapping[str, str] | None = None,
    active_rules: Sequence[GuardedRule] = (),
) -> InvoiceEvidenceProofData:
    """Verify an ``invoice_evidence_proof_v2`` receipt with zero private journal access.

    Fails closed if:
    - any digest mismatches the independently trusted digest or supplied bytes,
    - supplemental evidence cited by the proof is missing or tampered,
    - repaired/preserved/held key partitions overlap or disagree with replay,
    - cancelling-total flags or deltas disagree with replay, or
    - the exact delivered CSV bytes (or held sidecar CSV bytes) differ from replay.
    - a rule-backed proof is replayed without the executable rules the writer used.

    When ``active_rules`` is omitted, replay uses the executable rules embedded in
    the proof. A receiver may instead supply the same rules independently.
    """
    from dataforge.invoice_evidence import (
        InvoiceEvidenceProofData,
        evaluate_invoice_evidence,
        render_row_scoped_outputs,
    )

    saved = json.loads(receipt, object_pairs_hook=_unique_object)
    if not isinstance(saved, dict) or saved.get("status") not in ("ready", "applied", "staged"):
        raise ValueError("Provide a ready, applied, or staged invoice_evidence_v2 receipt.")
    proof = InvoiceEvidenceProofData.model_validate(saved.get("proof"))
    replay_rules = _replay_rules(proof, active_rules)
    if (
        proof.issuer_sha256 != expected_issuer_sha256
        or _sha(issuer_export) != expected_issuer_sha256
    ):
        raise ValueError("The issuer export does not match the independently authorized digest.")
    if _sha(before) != proof.before_sha256 or _sha(result) != proof.result_sha256:
        raise ValueError("A CSV snapshot does not match the invoice evidence proof.")
    if proof.release_mode == "row_scoped":
        if held is None or proof.held_sha256 is None or _sha(held) != proof.held_sha256:
            raise ValueError("The held-rows sidecar CSV is missing or mismatches the proof digest.")
    elif proof.held_sha256 is not None:
        raise ValueError("all_or_nothing proof must not declare a held_sha256.")

    # Verify every cited supplemental page against independently trusted digests.
    supp_exports = supplemental_exports or {}
    trusted_supp = expected_supplemental_sha256 or {}
    supp_specs: list[tuple[str, str, int, bool, float, tuple[str, ...]]] = []
    for page_id, recorded_sha in proof.supplemental_digests.items():
        if (
            page_id not in supp_exports
            or page_id not in trusted_supp
            or trusted_supp[page_id] != recorded_sha
            or _sha(supp_exports[page_id]) != recorded_sha
        ):
            raise ValueError(
                f"Supplemental evidence {page_id!r} is missing or fails independent digest check."
            )
        supp_specs.append((page_id, recorded_sha, 1, True, 1.0, ()))

    try:
        (
            verdicts,
            edits,
            _acq,
            _digests,
            _susp,
            replayed_apps,
            cancelling_detected,
            _target_total,
            _ref_total,
            net_delta,
            abs_row_delta,
            _budget_used,
        ) = evaluate_invoice_evidence(
            before=before,
            issuer_bytes=issuer_export,
            issuer=proof.issuer,
            edition=proof.edition,
            currency=proof.currency,
            amount_basis=proof.amount_basis,
            release_mode=proof.release_mode,
            supplemental_specs=supp_specs,
            supplemental_payloads=supp_exports,
            budget=len(supp_specs),
            active_rules=replay_rules,
            reference_scores=proof.reference_scores,
            live_scores=proof.live_scores,
            psi_limit=proof.psi_limit,
        )
    except csv.Error as exc:
        raise ValueError("The invoice evidence contains invalid CSV.") from exc

    if tuple(replayed_apps) != proof.rule_applications:
        raise ValueError("Replayed rule applications differ from the proof.")

    repaired_keys = tuple(v.key for v in verdicts if v.verdict == "repair")
    preserved_keys = tuple(v.key for v in verdicts if v.verdict == "preserve")
    held_keys = tuple(v.key for v in verdicts if v.verdict == "hold")
    if (
        repaired_keys != proof.repaired_keys
        or preserved_keys != proof.preserved_keys
        or held_keys != proof.held_keys
    ):
        raise ValueError("Replayed row verdicts differ from the proof partition.")
    if (
        cancelling_detected != proof.cancelling_error_detected
        or str(net_delta) != proof.net_delta
        or str(abs_row_delta) != proof.abs_row_delta
    ):
        raise ValueError("Replayed cancelling-total telemetry differs from the proof.")

    if proof.release_mode == "row_scoped":
        expected_result, expected_held = render_row_scoped_outputs(before, verdicts)
        if expected_result != result or expected_held != held:
            raise ValueError("Row-scoped staged or held CSV bytes differ from replay.")
    else:
        if held_keys:
            raise ValueError("all_or_nothing replay found unresolved rows.")
        expected_result = _csv_after_edits(
            before, edits, expected_sha256=proof.before_sha256, preserve_fields=True
        )
        if expected_result != result:
            raise ValueError("Delivered CSV bytes differ from exact evidence replay.")
    return proof


def _replay_rules(
    proof: InvoiceEvidenceProofData,
    supplied: Sequence[GuardedRule],
) -> tuple[GuardedRule, ...]:
    """Return the executable rules a receiver must replay, failing closed if they are missing."""
    supplied_rules = tuple(supplied)
    embedded = tuple(proof.active_rules)
    if supplied_rules and embedded and supplied_rules != embedded:
        raise ValueError("Supplied guarded rules differ from the executable rules in the proof.")
    resolved = supplied_rules or embedded
    if proof.rule_applications and not resolved:
        raise ValueError(
            "Rule-backed invoice replay requires the executable guarded rules used by the writer."
        )
    return resolved
