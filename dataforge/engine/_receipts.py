"""Receipt-assembly and verifier-summary helpers extracted from repair.py."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from dataforge.detectors.base import Issue
    from dataforge.engine.repair import (
        CandidateRepair,
        ProofObligation,
        ProofStatus,
        RepairFailure,
        RepairPipelineRequest,
        RootCause,
        RootCauseCategory,
    )
    from dataforge.repairers.base import ProposedFix, RepairAttempt
    from dataforge.safety import SafetyResult
    from dataforge.table import TableLike


def _candidate_repairs(
    attempt_groups: list[list[RepairAttempt]],
    *,
    df: TableLike | None = None,
    key_columns: tuple[str, ...] = (),
) -> list[CandidateRepair]:
    """Build public candidate payloads for every emitted repair proposal."""
    from dataforge.engine.repair import CandidateFix, CandidateRepair, _bind_proposed_record_key

    candidates: list[CandidateRepair] = []
    for attempts in attempt_groups:
        for attempt in attempts:
            if attempt.fix is None:
                continue
            proposed = attempt.fix
            if df is not None and key_columns:
                stamped = _bind_proposed_record_key(proposed, df, key_columns)
                if stamped is not None:
                    proposed = stamped
            candidates.append(
                CandidateRepair(
                    **CandidateFix.from_proposed(proposed).model_dump(),
                    verifier_reason=attempt.reason,
                )
            )
    return candidates


def _failed_attempts(attempt_groups: list[list[RepairAttempt]]) -> list[RepairFailure]:
    """Return failures for issue groups whose final status was not accepted."""
    from dataforge.engine.repair import RepairFailure

    return [
        RepairFailure.from_attempts(attempts)
        for attempts in attempt_groups
        if attempts and attempts[-1].status != "accepted"
    ]


def _root_cause_category(issue: Issue, attempts: list[RepairAttempt]) -> RootCauseCategory:
    """Classify the likely repair cause from deterministic issue evidence."""
    del attempts
    issue_type = issue.issue_type.lower()
    actual = str(issue.actual or "").strip().lower()
    expected = str(issue.expected or "").strip().lower()
    sentinel_values = {"", "na", "n/a", "null", "none", "nan", "nil", "-", "unknown"}

    if issue_type == "decimal_shift":
        return "decimal_shift"
    if issue_type in {"fd_violation", "functional_dependency"} or "fd" in issue_type:
        return "fd_conflict"
    if "domain" in issue_type or "accepted" in issue_type or "regex" in issue_type:
        return "domain_violation"
    if "duplicate" in issue_type or "unique" in issue_type or "key" in issue_type:
        return "duplicate_key_violation"
    if "relationship" in issue_type or "referential" in issue_type:
        return "referential_break"
    if actual in sentinel_values or expected in sentinel_values:
        return "sentinel_null_encoding"
    if issue_type in {"type_mismatch", "outlier"}:
        return "data_entry_error"
    return "unknown"


def _root_causes(
    issues: list[Issue],
    attempt_groups: list[list[RepairAttempt]],
) -> list[RootCause]:
    """Create one public root-cause diagnosis per detected issue."""
    from dataforge.engine.repair import RootCause

    diagnoses: list[RootCause] = []
    for issue, attempts in zip(issues, attempt_groups, strict=False):
        category = _root_cause_category(issue, attempts)
        final_reason = attempts[-1].reason if attempts else issue.reason
        diagnoses.append(
            RootCause(
                row=issue.row,
                column=issue.column,
                issue_type=issue.issue_type,
                category=category,
                confidence=issue.confidence,
                reason=final_reason if category == "unknown" else issue.reason,
            )
        )
    return diagnoses


def _verifier_kind_for_result(
    reason: str,
    *,
    used_differential: bool,
) -> Literal["smt", "direct", "differential"]:
    """Report which verifier actually produced the decision rather than always blaming SMT."""
    lowered = reason.lower()
    if "direct" in lowered and "smt" not in lowered:
        return "direct"
    if "disagree" in lowered or used_differential:
        return "differential"
    return "smt"


def _proof_obligations(attempt_groups: list[list[RepairAttempt]]) -> list[ProofObligation]:
    """Expose every safety/verifier obligation evaluated during repair."""
    from dataforge.engine.repair import ProofObligation

    obligations: list[ProofObligation] = []
    for attempts in attempt_groups:
        for attempt in attempts:
            issue = attempt.issue
            if attempt.status in {"denied", "escalated"}:
                verifier: Literal["smt", "direct", "differential", "sql", "safety", "repairer"] = (
                    "safety"
                )
            elif attempt.status == "attempted_not_fixed" and attempt.fix is None:
                verifier = "repairer"
            else:
                verifier = _verifier_kind_for_result(attempt.reason, used_differential=False)
            status: ProofStatus = (
                attempt.status
                if attempt.status
                in {
                    "accepted",
                    "rejected",
                    "unknown",
                    "denied",
                    "escalated",
                    "attempted_not_fixed",
                }
                else "not_run"
            )
            obligations.append(
                ProofObligation(
                    obligation_id=(
                        f"{verifier}::{issue.issue_type}::{issue.row}::"
                        f"{issue.column}::attempt::{attempt.attempt_number}"
                    ),
                    verifier=verifier,
                    status=status,
                    reason=attempt.reason,
                    unsat_core=tuple(attempt.unsat_core),
                )
            )
    return obligations


def _receipt_limitations(
    request: RepairPipelineRequest,
    failures: list[RepairFailure],
    batch_safety: SafetyResult,
    txn_id: str | None,
    scope_guard_reason: str | None = None,
) -> list[str]:
    """Describe honest limits for the exact receipt payload."""
    from dataforge.safety import SafetyVerdict

    limitations: list[str] = []
    if scope_guard_reason is not None:
        # A silent downgrade is the failure mode to avoid: the user would believe a
        # certificate applied when it had been withdrawn. Recorded in the receipt so the
        # withdrawal is durable evidence rather than a console line that scrolls away.
        limitations.append(f"Corrector auto-apply withdrawn: {scope_guard_reason}")
    if request.mode == "dry_run":
        limitations.append("Dry run only; no source data was mutated.")
    if txn_id is None:
        limitations.append("No reversible transaction id exists for this run.")
    if failures:
        limitations.append("Some issues abstained or failed repair; see failure_reasons.")
    if batch_safety.verdict != SafetyVerdict.ALLOW:
        limitations.append(batch_safety.reason)
    if request.allow_llm:
        limitations.append(
            "LLM-originated candidates remain subordinate to safety and verifier gates."
        )
    return limitations


def _patch_plan_sha256(source_sha256: str, fixes: list[ProposedFix]) -> str | None:
    """Return a stable hash for the ordered local patch plan."""
    if not fixes:
        return None
    payload = {
        "source_sha256": source_sha256,
        "fixes": [
            {
                "row": fix.fix.row,
                "column": fix.fix.column,
                "old_value": fix.fix.old_value,
                "new_value": fix.fix.new_value,
                "operation": fix.fix.operation,
                "detector_id": fix.fix.detector_id,
                "provenance": fix.provenance,
                "record_key": dict(fix.fix.record_key),
            }
            for fix in fixes
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _receipt_verifier_verdict(
    fixes: list[ProposedFix],
    failures: list[RepairFailure],
    attempt_groups: list[list[RepairAttempt]] | None = None,
) -> str:
    """Summarize verifier outcomes for the public repair receipt."""
    statuses = {failure.status for failure in failures}
    if attempt_groups is not None:
        for group in attempt_groups:
            for attempt in group:
                if attempt.status in {"unknown", "rejected"}:
                    statuses.add(attempt.status)
    if "unknown" in statuses:
        return "unknown"
    if "rejected" in statuses:
        return "reject"
    if fixes:
        return "accept"
    return "not_run"
