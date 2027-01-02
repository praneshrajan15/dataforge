"""Evidence-backed multi-source invoice reconciliation (invoice_evidence_v2).

Fuses:
- transactional locking & byte-preserving CSV edits from ``approved_batch`` / ``invoice_reconciliation``,
- budgeted supplemental evidence acquisition gated by ``dataforge.evidence.conformal_policy``,
- typed, revocable, auto-suspending rules from ``dataforge.rules``,
- explicit amount-basis checks and cancelling-total detection (DataRanger trap),
- journal-free receiver replay via ``invoice_evidence_proof_v2``.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dataforge.approved_batch import (
    ApprovedBatch,
    ApprovedEdit,
    BatchOutcomeUnknownError,
    _csv_after_edits,
    _execute_reconciled_csv,
    _record_path,
)
from dataforge.evidence.conformal_policy import (
    ConformalAcquisitionDecision,
    PageCandidate,
    PageOutcome,
    select_next_page,
)
from dataforge.invoice_reconciliation import (
    _KEYS,
    InvoiceKey,
    Mode,
    _key,
    _ReconciliationError,
    _rows,
    _sha,
    _unique_object,
)
from dataforge.rules.engine import GuardedRule, RuleSuspensionEvent, apply_rules
from dataforge.transactions.files import SourceLockError, atomic_write_bytes, source_path_lock

_DIGEST = r"^[0-9a-f]{64}$"
_MAJOR_AMOUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
_MINOR_AMOUNT = re.compile(r"[0-9]+")

AmountBasis = Literal[
    "gross_total_usd_major",
    "net_total_usd_major",
    "gross_total_usd_minor",
]
ReleaseMode = Literal["all_or_nothing", "row_scoped"]


class SupplementalPage(BaseModel):
    """One costed, hash-pinned supplemental evidence export inside operator state."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    page_id: str = Field(min_length=1, max_length=128)
    path: str
    sha256: str = Field(pattern=_DIGEST)
    cost: int = Field(ge=1, le=128)
    firm: bool = True
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    scope_keys: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_path(self) -> Self:
        resolved = Path(self.path)
        if (
            not resolved.is_absolute()
            or str(resolved.resolve()) != self.path
            or resolved.suffix.lower() != ".csv"
        ):
            raise ValueError("Supplemental page paths must be resolved absolute .csv files.")
        return self


class InvoiceEvidenceAuthorization(BaseModel):
    """Operator authorization binding a target CSV, primary issuer, budget, and release mode."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal["invoice_evidence_v2"] = "invoice_evidence_v2"
    authorization_id: str = Field(min_length=1, max_length=100)
    target: str
    source: str
    source_sha256: str = Field(pattern=_DIGEST)
    issuer: str = Field(min_length=1)
    edition: str = Field(min_length=1)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    amount_basis: AmountBasis = "gross_total_usd_major"
    release_mode: ReleaseMode = "all_or_nothing"
    staged_output: str | None = None
    held_output: str | None = None
    budget: int = Field(default=0, ge=0, le=128)
    supplemental_pages: tuple[SupplementalPage, ...] = ()
    active_rules: tuple[GuardedRule, ...] = ()
    page_history: tuple[PageOutcome, ...] = ()
    reference_scores: tuple[float, ...] = ()
    live_scores: tuple[float, ...] = ()
    psi_limit: float = Field(default=0.25, gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_contract(self) -> Self:
        for name in (self.target, self.source):
            path = Path(name)
            if (
                not path.is_absolute()
                or str(path.resolve()) != name
                or path.suffix.lower() != ".csv"
            ):
                raise ValueError("Use resolved absolute paths to CSV files.")
        if self.target == self.source:
            raise ValueError("The issuer export must be separate from its target.")
        seen_pages = set()
        for page in self.supplemental_pages:
            if page.page_id in seen_pages:
                raise ValueError(f"Duplicate supplemental page_id: {page.page_id!r}.")
            seen_pages.add(page.page_id)
        if self.release_mode == "row_scoped":
            if not self.staged_output or not self.held_output:
                raise ValueError("row_scoped release requires staged_output and held_output.")
            distinct = {self.target, self.source, self.staged_output, self.held_output}
            if len(distinct) != 4:
                raise ValueError("target, source, staged_output, and held_output must be distinct.")
            for out_name in (self.staged_output, self.held_output):
                out_path = Path(out_name)
                if (
                    not out_path.is_absolute()
                    or str(out_path.resolve()) != out_name
                    or out_path.suffix.lower() != ".csv"
                ):
                    raise ValueError("staged_output and held_output must be absolute .csv paths.")
        elif self.staged_output is not None or self.held_output is not None:
            raise ValueError("staged_output and held_output are only valid in row_scoped mode.")
        _require_finite_psi_inputs(self.reference_scores, self.live_scores, self.psi_limit)
        return self

    @classmethod
    def load(cls, contract_path: Path, *, state_root: Path) -> Self:
        root = state_root.resolve()
        contract_path = contract_path.resolve()
        if not contract_path.is_relative_to(root) or not contract_path.is_file():
            raise ValueError("Keep the authorization file inside the operator state directory.")
        raw_bytes = contract_path.read_bytes()
        # Reject duplicate JSON keys before delegating to Pydantic JSON strict validation
        # (JSON mode accepts JSON arrays for tuple fields while keeping type checks strict).
        json.loads(raw_bytes, object_pairs_hook=_unique_object)
        policy = cls.model_validate_json(raw_bytes)
        source, target = Path(policy.source), Path(policy.target)
        if not source.is_relative_to(root) or target.is_relative_to(root):
            raise ValueError(
                "Keep the issuer export inside operator state and the target outside it."
            )
        for page in policy.supplemental_pages:
            if not Path(page.path).is_relative_to(root):
                raise ValueError("Keep supplemental evidence exports inside operator state.")
        if policy.release_mode == "row_scoped":
            assert policy.staged_output is not None and policy.held_output is not None
            if Path(policy.staged_output).is_relative_to(root) or Path(
                policy.held_output
            ).is_relative_to(root):
                raise ValueError("Keep staged_output and held_output outside operator state.")
        return policy


class RowEvidenceVerdict(BaseModel):
    """Per-row reconciliation verdict with citations and cancelling-partner links."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    key: InvoiceKey
    verdict: Literal["repair", "preserve", "hold"]
    code: str
    reason: str
    old_value: str
    new_value: str | None = None
    basis_verified: str | None = None
    evidence_ids: tuple[str, ...] = ()
    missing_pages: tuple[str, ...] = ()
    cancelling_partner_keys: tuple[InvoiceKey, ...] = ()
    rule_id: str | None = None
    calibration_digest: str | None = None
    new_currency: str | None = None


class AcquisitionStep(BaseModel):
    """Audit trace for one budgeted supplemental page query."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    page_id: str
    cost: int
    sha256: str
    resolved_count: int
    decision: ConformalAcquisitionDecision


class InvoiceEvidenceProofData(BaseModel):
    """Independent replay payload for ``invoice_evidence_proof_v2``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal["invoice_evidence_proof_v2"] = "invoice_evidence_proof_v2"
    issuer: str
    edition: str
    currency: str
    amount_basis: AmountBasis
    release_mode: ReleaseMode
    issuer_sha256: str = Field(pattern=_DIGEST)
    before_sha256: str = Field(pattern=_DIGEST)
    result_sha256: str = Field(pattern=_DIGEST)
    held_sha256: str | None = Field(default=None, pattern=_DIGEST)
    supplemental_digests: dict[str, str] = Field(default_factory=dict)
    repaired_keys: tuple[InvoiceKey, ...] = ()
    preserved_keys: tuple[InvoiceKey, ...] = ()
    held_keys: tuple[InvoiceKey, ...] = ()
    cancelling_error_detected: bool = False
    net_delta: str = "0"
    abs_row_delta: str = "0"
    rule_applications: tuple[dict[str, str], ...] = ()
    active_rules: tuple[GuardedRule, ...] = ()
    reference_scores: tuple[float, ...] = ()
    live_scores: tuple[float, ...] = ()
    psi_limit: float = 0.25

    @model_validator(mode="after")
    def check_finite_psi_inputs(self) -> Self:
        _require_finite_psi_inputs(self.reference_scores, self.live_scores, self.psi_limit)
        return self


class InvoiceEvidenceReceipt(BaseModel):
    """Complete result of an ``invoice_evidence_v2`` preview or apply run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready", "confirmed", "applied", "staged", "held", "unresolved"]
    code: str
    reason: str
    release_mode: ReleaseMode = "all_or_nothing"
    digest: str | None = None
    target_sha256: str | None = None
    source_sha256: str | None = None
    result_sha256: str | None = None
    held_sha256: str | None = None
    cancelling_error_detected: bool = False
    target_total: str = "0"
    reference_total: str = "0"
    net_delta: str = "0"
    abs_row_delta: str = "0"
    budget_used: int = 0
    budget_remaining: int = 0
    row_verdicts: tuple[RowEvidenceVerdict, ...] = ()
    acquisition_log: tuple[AcquisitionStep, ...] = ()
    rule_suspensions: tuple[RuleSuspensionEvent, ...] = ()
    proof: InvoiceEvidenceProofData | None = None


def _require_finite_psi_inputs(
    reference_scores: tuple[float, ...],
    live_scores: tuple[float, ...],
    psi_limit: float,
) -> None:
    """Reject PSI inputs that JSON receipts cannot round-trip."""
    if not math.isfinite(psi_limit):
        raise ValueError("psi_limit must be a finite number.")
    if any(not math.isfinite(score) for score in (*reference_scores, *live_scores)):
        raise ValueError("PSI reference_scores and live_scores must be finite.")


def parse_basis_amount(value: str, basis: AmountBasis, key: InvoiceKey) -> Decimal:
    """Parse an amount strictly according to its declared basis (no silent coercion)."""
    if basis == "gross_total_usd_minor":
        if _MINOR_AMOUNT.fullmatch(value) is None:
            raise _ReconciliationError(
                "invalid_amount_basis",
                "Minor-unit basis requires nonnegative integer cents with no decimal point.",
                key,
            )
        return Decimal(value)
    if _MAJOR_AMOUNT.fullmatch(value) is None:
        raise _ReconciliationError(
            "invalid_amount",
            "Major-unit basis requires nonnegative decimal units with optional US grouping.",
            key,
        )
    return Decimal(value.replace(",", ""))


def _load_issuer_map(
    payload: bytes,
    *,
    issuer: str,
    edition: str,
    amount_basis: AmountBasis,
    evidence_id: str,
) -> tuple[dict[InvoiceKey, tuple[Decimal, str, str]], set[InvoiceKey]]:
    """Return valid unique issuer references and any keys with contradictions/basis errors."""
    fields = (*_KEYS, "amount", "issuer", "edition", "amount_basis")
    valid: dict[InvoiceKey, tuple[Decimal, str, str]] = {}
    conflicts: set[InvoiceKey] = set()
    for row in _rows(payload, fields, f"Evidence {evidence_id}"):
        key = _key(row)
        if row["issuer"] != issuer or row["edition"] != edition:
            conflicts.add(key)
            continue
        if row["amount_basis"] != amount_basis:
            conflicts.add(key)
            continue
        try:
            amount = parse_basis_amount(row["amount"], amount_basis, key)
        except _ReconciliationError:
            conflicts.add(key)
            continue
        if key in valid:
            if valid[key][0] != amount:
                conflicts.add(key)
            continue
        valid[key] = (amount, row["amount"], evidence_id)
    for bad in conflicts:
        valid.pop(bad, None)
    return valid, conflicts


def _detect_cancelling_deltas(
    deltas: Mapping[InvoiceKey, Decimal],
) -> tuple[bool, Decimal, Decimal, dict[InvoiceKey, tuple[InvoiceKey, ...]]]:
    """Identify aggregate cancellation and exact opposite-sign row pairs."""
    net_delta = sum(deltas.values(), Decimal("0"))
    abs_row_delta = sum((abs(d) for d in deltas.values()), Decimal("0"))
    partners: dict[InvoiceKey, tuple[InvoiceKey, ...]] = {}
    nonzero = [(key, delta) for key, delta in deltas.items() if delta != Decimal("0")]
    has_opposing_pair = False
    for key, delta in nonzero:
        opposing = tuple(
            sorted(
                other for other, other_delta in nonzero if other != key and other_delta == -delta
            )
        )
        if opposing:
            has_opposing_pair = True
            partners[key] = opposing
    detected = (net_delta == Decimal("0") and abs_row_delta > Decimal("0")) or has_opposing_pair
    return detected, net_delta, abs_row_delta, partners


def _serialize_csv_subset(
    columns: Sequence[str],
    rows: Sequence[dict[str, str]],
    *,
    extra_columns: Sequence[str] = (),
) -> bytes:
    buffer = io.StringIO(newline="")
    fieldnames = [*columns, *extra_columns]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8")


def _extract_columns(payload: bytes) -> list[str]:
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    return next(reader, [])


def evaluate_invoice_evidence(
    *,
    before: bytes,
    issuer_bytes: bytes,
    issuer: str,
    edition: str,
    currency: str,
    amount_basis: AmountBasis,
    release_mode: ReleaseMode,
    supplemental_specs: Sequence[tuple[str, str, int, bool, float, tuple[str, ...]]] = (),
    supplemental_payloads: Mapping[str, bytes] | None = None,
    budget: int = 0,
    active_rules: Sequence[GuardedRule] = (),
    page_history: Sequence[PageOutcome] = (),
    reference_scores: Sequence[float] = (),
    live_scores: Sequence[float] = (),
    psi_limit: float = 0.25,
) -> tuple[
    list[RowEvidenceVerdict],
    list[ApprovedEdit],
    list[AcquisitionStep],
    dict[str, str],
    list[RuleSuspensionEvent],
    list[dict[str, str]],
    bool,
    Decimal,
    Decimal,
    Decimal,
    Decimal,
    int,
]:
    """Pure evaluation core shared by reconciliation execution and independent receiver replay.

    ``supplemental_specs`` tuples hold ``(page_id, expected_sha256, cost, firm, confidence, scope_keys)``.
    """
    target_rows = _rows(before, (*_KEYS, "amount"), "Invoice CSV")
    if not target_rows:
        raise _ReconciliationError("empty_target", "The invoice CSV has no records to reconcile.")

    primary_map, primary_conflicts = _load_issuer_map(
        issuer_bytes,
        issuer=issuer,
        edition=edition,
        amount_basis=amount_basis,
        evidence_id="primary",
    )

    # First pass: inspect target uniqueness, scope, and rule applicability against primary refs.
    authoritative_amounts: dict[InvoiceKey, Decimal] = {
        key: val[0] for key, val in primary_map.items()
    }
    rule_batch = apply_rules(
        target_rows,
        active_rules,
        current_edition=edition,
        authoritative_values=authoritative_amounts,
        reference_scores=reference_scores,
        live_scores=live_scores,
    )
    apps_by_row = {app.row_index: app for app in rule_batch.applications}
    effective_rows = [dict(row) for row in target_rows]
    for app in rule_batch.applications:
        effective_rows[app.row_index][app.column] = app.new_value
        if app.currency_update is not None:
            effective_rows[app.row_index]["currency"] = app.currency_update

    # Determine which rows need supplemental evidence.
    seen_keys: set[InvoiceKey] = set()
    duplicate_keys: set[InvoiceKey] = set()
    unresolved_keys: set[InvoiceKey] = set()
    for row in effective_rows:
        key = _key(row)
        if key in seen_keys:
            duplicate_keys.add(key)
        seen_keys.add(key)
        if key not in primary_map and key not in primary_conflicts:
            unresolved_keys.add(key)

    # Budgeted supplemental acquisition gated by conformal_policy.
    combined_map = dict(primary_map)
    combined_conflicts = set(primary_conflicts)
    acquired_digests: dict[str, str] = {}
    acquisition_log: list[AcquisitionStep] = []
    budget_remaining = budget
    acquired_ids: set[str] = set()
    supp_payloads = supplemental_payloads or {}
    history_list = list(page_history)
    contradiction_seen = bool(combined_conflicts)

    while unresolved_keys and budget_remaining > 0:
        candidates = []
        spec_by_id: dict[str, tuple[str, str, int, bool, float, tuple[str, ...]]] = {}
        for spec in supplemental_specs:
            page_id, expected_sha, cost, firm, conf, scope_keys = spec
            if page_id in acquired_ids or page_id not in supp_payloads:
                continue
            scope_set = set(scope_keys)
            est = (
                sum(1 for k in unresolved_keys if k[0] in scope_set)
                if scope_set
                else len(unresolved_keys)
            )
            if est <= 0:
                continue
            spec_by_id[page_id] = spec
            candidates.append(
                PageCandidate(
                    page_id=page_id,
                    cost=cost,
                    firm=firm,
                    estimated_resolutions=est,
                    confidence=conf,
                )
            )
        if not candidates:
            break
        decision = select_next_page(
            candidates,
            remaining_budget=budget_remaining,
            history=history_list,
            reference_scores=reference_scores,
            live_scores=live_scores,
            psi_limit=psi_limit,
            contradiction_seen=contradiction_seen,
        )
        if decision.action != "acquire" or decision.selected_page_id is None:
            break
        page_id = decision.selected_page_id
        _, expected_sha, cost, _, conf, _ = spec_by_id[page_id]
        raw_page = supp_payloads[page_id]
        actual_sha = _sha(raw_page)
        if actual_sha != expected_sha:
            raise _ReconciliationError(
                "supplemental_digest_mismatch",
                f"Supplemental page {page_id!r} failed SHA-256 verification.",
            )
        budget_remaining -= cost
        acquired_ids.add(page_id)
        acquired_digests[page_id] = actual_sha
        page_map, page_conflicts = _load_issuer_map(
            raw_page,
            issuer=issuer,
            edition=edition,
            amount_basis=amount_basis,
            evidence_id=page_id,
        )
        page_has_conflict = bool(page_conflicts)
        resolved_here = 0
        for key, entry in page_map.items():
            if key in combined_conflicts:
                page_has_conflict = True
                continue
            if key in combined_map:
                if combined_map[key][0] != entry[0]:
                    combined_conflicts.add(key)
                    combined_map.pop(key, None)
                    page_has_conflict = True
                continue
            combined_map[key] = entry
            if key in unresolved_keys:
                unresolved_keys.remove(key)
                resolved_here += 1
        combined_conflicts.update(page_conflicts)
        for bad in page_conflicts:
            combined_map.pop(bad, None)
            unresolved_keys.discard(bad)
        contradiction_seen = contradiction_seen or page_has_conflict
        acquisition_log.append(
            AcquisitionStep(
                page_id=page_id,
                cost=cost,
                sha256=actual_sha,
                resolved_count=resolved_here,
                decision=decision,
            )
        )
        history_list.append(
            PageOutcome(
                page_id=page_id,
                confidence=conf,
                resolved=resolved_here > 0,
                cost=cost,
                contradicts_prior=page_has_conflict,
            )
        )

    # Compute row-level deltas for cancelling-total detection.
    deltas: dict[InvoiceKey, Decimal] = {}
    target_total = Decimal("0")
    reference_total = Decimal("0")
    parsed_amounts: dict[int, Decimal] = {}
    for index, eff_row in enumerate(effective_rows):
        orig_row = target_rows[index]
        key = _key(eff_row)
        basis_mismatch = "amount_basis" in eff_row and eff_row["amount_basis"] != amount_basis
        if basis_mismatch and index in apps_by_row and active_rules:
            rule_obj = next(
                (r for r in active_rules if r.rule_id == apps_by_row[index].rule_id), None
            )
            if rule_obj is not None and rule_obj.target_basis == amount_basis:
                basis_mismatch = False
        if basis_mismatch:
            continue
        try:
            amt = parse_basis_amount(eff_row["amount"], amount_basis, key)
        except _ReconciliationError:
            continue
        parsed_amounts[index] = amt
        target_total += amt
        if (
            key in combined_map
            and key not in duplicate_keys
            and (orig_row["currency"] == currency or eff_row["currency"] == currency)
        ):
            ref_amt = combined_map[key][0]
            reference_total += ref_amt
            deltas[key] = ref_amt - amt

    cancelling_detected, net_delta, abs_row_delta, cancelling_partners = _detect_cancelling_deltas(
        deltas
    )

    # Build final per-row verdicts and ApprovedEdits.
    available_missing_pages = tuple(
        spec[0] for spec in supplemental_specs if spec[0] not in acquired_ids
    )
    verdicts: list[RowEvidenceVerdict] = []
    edits: list[ApprovedEdit] = []
    rule_apps_proof: list[dict[str, str]] = []

    for index, orig_row in enumerate(target_rows):
        eff_row = effective_rows[index]
        key = _key(eff_row)
        row_app = apps_by_row.get(index)
        orig_basis_ok = "amount_basis" not in orig_row or orig_row["amount_basis"] == amount_basis
        rule_fixes_basis = False
        if row_app is not None:
            rule_obj = next((r for r in active_rules if r.rule_id == row_app.rule_id), None)
            rule_fixes_basis = rule_obj is not None and rule_obj.target_basis == amount_basis

        if key in duplicate_keys:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="duplicate_target",
                    reason="Target repeats an invoice identity.",
                    old_value=orig_row["amount"],
                )
            )
            continue
        if eff_row["currency"] != currency:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="unsupported_currency",
                    reason=f"Expected currency {currency}.",
                    old_value=orig_row["amount"],
                )
            )
            continue
        if any(
            field in orig_row and orig_row[field] != expected
            for field, expected in (("issuer", issuer), ("edition", edition))
        ):
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="target_scope_mismatch",
                    reason="Target issuer or edition differs from authorization.",
                    old_value=orig_row["amount"],
                )
            )
            continue
        if not orig_basis_ok and not rule_fixes_basis:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="basis_mismatch",
                    reason="Target amount_basis differs from authorized basis with no active rule.",
                    old_value=orig_row["amount"],
                )
            )
            continue
        if index not in parsed_amounts:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="invalid_amount",
                    reason="Target amount does not match the authorized basis syntax.",
                    old_value=orig_row["amount"],
                )
            )
            continue
        if key in combined_conflicts:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="contradictory_evidence",
                    reason="Authorized evidence sources disagree or carry invalid basis/edition.",
                    old_value=orig_row["amount"],
                )
            )
            continue
        if key not in combined_map:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="hold",
                    code="missing_evidence",
                    reason="No authorized primary or acquired supplemental record matches this key.",
                    old_value=orig_row["amount"],
                    missing_pages=available_missing_pages,
                )
            )
            continue

        ref_amt, ref_raw, evidence_id = combined_map[key]
        eff_amt = parsed_amounts[index]
        partners = cancelling_partners.get(key, ())
        new_currency = (
            row_app.currency_update
            if row_app is not None
            and row_app.currency_update is not None
            and orig_row["currency"] != row_app.currency_update
            else None
        )
        amount_unchanged = row_app is None or eff_row["amount"] == orig_row["amount"]
        if eff_amt == ref_amt and amount_unchanged and new_currency is None:
            verdicts.append(
                RowEvidenceVerdict(
                    key=key,
                    verdict="preserve",
                    code="confirmed_by_evidence",
                    reason="Amount agrees with authorized evidence.",
                    old_value=orig_row["amount"],
                    new_value=orig_row["amount"],
                    basis_verified=amount_basis,
                    evidence_ids=(evidence_id,),
                    cancelling_partner_keys=partners,
                    rule_id=row_app.rule_id if row_app else None,
                    calibration_digest=row_app.calibration_digest if row_app else None,
                )
            )
            if row_app is not None:
                rule_apps_proof.append(
                    {"rule_id": row_app.rule_id, "calibration_digest": row_app.calibration_digest}
                )
            continue

        new_val = ref_raw
        verdicts.append(
            RowEvidenceVerdict(
                key=key,
                verdict="repair",
                code="repaired_by_rule_and_evidence" if row_app else "repaired_by_evidence",
                reason="Authorized evidence establishes the corrected amount.",
                old_value=orig_row["amount"],
                new_value=new_val,
                basis_verified=amount_basis,
                evidence_ids=(evidence_id,),
                cancelling_partner_keys=partners,
                rule_id=row_app.rule_id if row_app else None,
                calibration_digest=row_app.calibration_digest if row_app else None,
                new_currency=new_currency,
            )
        )
        if orig_row["amount"] != new_val:
            edits.append(
                ApprovedEdit(
                    row=index,
                    column="amount",
                    old_value=orig_row["amount"],
                    new_value=new_val,
                )
            )
        if new_currency is not None:
            edits.append(
                ApprovedEdit(
                    row=index,
                    column="currency",
                    old_value=orig_row["currency"],
                    new_value=new_currency,
                )
            )
        if row_app is not None:
            rule_apps_proof.append(
                {"rule_id": row_app.rule_id, "calibration_digest": row_app.calibration_digest}
            )

    return (
        verdicts,
        edits,
        acquisition_log,
        acquired_digests,
        list(rule_batch.suspensions),
        rule_apps_proof,
        cancelling_detected,
        target_total,
        reference_total,
        net_delta,
        abs_row_delta,
        budget - budget_remaining,
    )


def render_row_scoped_outputs(
    before: bytes,
    verdicts: Sequence[RowEvidenceVerdict],
) -> tuple[bytes, bytes]:
    """Produce (staged_csv_bytes, held_sidecar_csv_bytes) without mutating ``before``."""
    columns = _extract_columns(before)
    rows = _rows(before, (*_KEYS, "amount"), "Invoice CSV")
    staged_rows: list[dict[str, str]] = []
    held_rows: list[dict[str, str]] = []
    for row, verdict in zip(rows, verdicts, strict=True):
        if verdict.verdict == "hold":
            held_copy = dict(row)
            held_copy["df_reason_code"] = verdict.code
            held_copy["df_evidence_ids"] = ";".join(verdict.evidence_ids)
            held_copy["df_missing_pages"] = ";".join(verdict.missing_pages)
            held_rows.append(held_copy)
        else:
            staged_copy = dict(row)
            if verdict.verdict == "repair" and verdict.new_value is not None:
                staged_copy["amount"] = verdict.new_value
            if verdict.verdict == "repair" and verdict.new_currency is not None:
                staged_copy["currency"] = verdict.new_currency
            staged_rows.append(staged_copy)
    staged_bytes = _serialize_csv_subset(columns, staged_rows)
    held_bytes = _serialize_csv_subset(
        columns,
        held_rows,
        extra_columns=("df_reason_code", "df_evidence_ids", "df_missing_pages"),
    )
    return staged_bytes, held_bytes


def reconcile_invoice_evidence(
    policy: InvoiceEvidenceAuthorization,
    *,
    state_root: Path,
    contract_path: Path | None = None,
    mode: Mode = "preview",
    expected_target_sha256: str | None = None,
) -> InvoiceEvidenceReceipt:
    """Execute ``invoice_evidence_v2`` reconciliation with strict locking and proof emission."""
    target = Path(policy.target)
    digest = snapshot = None
    try:
        if mode not in ("preview", "apply"):
            raise _ReconciliationError("invalid_mode", "Use preview or apply.")
        root = state_root.resolve()
        if not Path(policy.source).is_relative_to(root) or target.is_relative_to(root):
            raise _ReconciliationError(
                "invalid_authorization",
                "Keep the issuer export inside operator state and the target outside it.",
            )
        contract_sha = _sha(policy.model_dump_json().encode())
        tracking = _record_path(root, _sha(str(target).encode())).with_suffix(".evidence-v2.json")
        with source_path_lock(tracking):
            if target.resolve() != target or not target.is_file():
                raise _ReconciliationError(
                    "invalid_target", "The authorized target must be an existing local CSV path."
                )
            source_path = Path(policy.source)
            if source_path.resolve() != source_path or not source_path.is_file():
                raise _ReconciliationError(
                    "missing_source", "The authorized issuer export is unavailable."
                )
            issuer_bytes = source_path.read_bytes()
            if _sha(issuer_bytes) != policy.source_sha256:
                raise _ReconciliationError(
                    "source_changed", "The issuer export differs from the authorized digest."
                )
            before = target.read_bytes()
            snapshot = _sha(before)
            if expected_target_sha256 is not None and snapshot != expected_target_sha256:
                raise _ReconciliationError(
                    "target_changed", "The invoice CSV changed since preview."
                )

            supp_specs = [
                (p.page_id, p.sha256, p.cost, p.firm, p.confidence, p.scope_keys)
                for p in policy.supplemental_pages
            ]
            supp_payloads: dict[str, bytes] = {}
            for page in policy.supplemental_pages:
                p_path = Path(page.path)
                if p_path.resolve() == p_path and p_path.is_file():
                    supp_payloads[page.page_id] = p_path.read_bytes()

            (
                verdicts,
                edits,
                acquisition_log,
                acquired_digests,
                suspensions,
                rule_apps_proof,
                cancelling_detected,
                target_total,
                reference_total,
                net_delta,
                abs_row_delta,
                budget_used,
            ) = evaluate_invoice_evidence(
                before=before,
                issuer_bytes=issuer_bytes,
                issuer=policy.issuer,
                edition=policy.edition,
                currency=policy.currency,
                amount_basis=policy.amount_basis,
                release_mode=policy.release_mode,
                supplemental_specs=supp_specs,
                supplemental_payloads=supp_payloads,
                budget=policy.budget,
                active_rules=policy.active_rules,
                page_history=policy.page_history,
                reference_scores=policy.reference_scores,
                live_scores=policy.live_scores,
                psi_limit=policy.psi_limit,
            )

            repaired_keys = tuple(v.key for v in verdicts if v.verdict == "repair")
            preserved_keys = tuple(v.key for v in verdicts if v.verdict == "preserve")
            held_keys = tuple(v.key for v in verdicts if v.verdict == "hold")
            budget_remaining = policy.budget - budget_used

            if policy.release_mode == "all_or_nothing":
                if held_keys:
                    return InvoiceEvidenceReceipt(
                        status="held",
                        code="unresolved_rows",
                        reason=f"Held entire target: {len(held_keys)} unresolved row(s).",
                        release_mode=policy.release_mode,
                        target_sha256=snapshot,
                        source_sha256=policy.source_sha256,
                        cancelling_error_detected=cancelling_detected,
                        target_total=str(target_total),
                        reference_total=str(reference_total),
                        net_delta=str(net_delta),
                        abs_row_delta=str(abs_row_delta),
                        budget_used=budget_used,
                        budget_remaining=budget_remaining,
                        row_verdicts=tuple(verdicts),
                        acquisition_log=tuple(acquisition_log),
                        rule_suspensions=tuple(suspensions),
                    )
                if not edits:
                    return InvoiceEvidenceReceipt(
                        status="confirmed",
                        code="already_matches",
                        reason="All invoice amounts agree with authorized evidence.",
                        release_mode=policy.release_mode,
                        target_sha256=snapshot,
                        source_sha256=policy.source_sha256,
                        cancelling_error_detected=cancelling_detected,
                        target_total=str(target_total),
                        reference_total=str(reference_total),
                        net_delta=str(net_delta),
                        abs_row_delta=str(abs_row_delta),
                        budget_used=budget_used,
                        budget_remaining=budget_remaining,
                        row_verdicts=tuple(verdicts),
                        acquisition_log=tuple(acquisition_log),
                        rule_suspensions=tuple(suspensions),
                    )
                intended = _csv_after_edits(
                    before, edits, expected_sha256=snapshot, preserve_fields=True
                )
                proof = InvoiceEvidenceProofData(
                    issuer=policy.issuer,
                    edition=policy.edition,
                    currency=policy.currency,
                    amount_basis=policy.amount_basis,
                    release_mode=policy.release_mode,
                    issuer_sha256=policy.source_sha256,
                    before_sha256=snapshot,
                    result_sha256=_sha(intended),
                    supplemental_digests=acquired_digests,
                    repaired_keys=repaired_keys,
                    preserved_keys=preserved_keys,
                    held_keys=held_keys,
                    cancelling_error_detected=cancelling_detected,
                    net_delta=str(net_delta),
                    abs_row_delta=str(abs_row_delta),
                    rule_applications=tuple(rule_apps_proof),
                    active_rules=policy.active_rules,
                    reference_scores=policy.reference_scores,
                    live_scores=policy.live_scores,
                    psi_limit=policy.psi_limit,
                )
                if mode == "preview":
                    return InvoiceEvidenceReceipt(
                        status="ready",
                        code="correction_available",
                        reason="Authorized evidence supports these corrections.",
                        release_mode=policy.release_mode,
                        target_sha256=snapshot,
                        source_sha256=policy.source_sha256,
                        result_sha256=_sha(intended),
                        cancelling_error_detected=cancelling_detected,
                        target_total=str(target_total),
                        reference_total=str(reference_total),
                        net_delta=str(net_delta),
                        abs_row_delta=str(abs_row_delta),
                        budget_used=budget_used,
                        budget_remaining=budget_remaining,
                        row_verdicts=tuple(verdicts),
                        acquisition_log=tuple(acquisition_log),
                        rule_suspensions=tuple(suspensions),
                        proof=proof,
                    )

                batch = ApprovedBatch(
                    backend="csv",
                    target=policy.target,
                    source_sha256=snapshot,
                    review_id=f"invoice-evidence-v2:{contract_sha[:48]}",
                    edits=tuple(edits),
                )
                digest = batch.sha256()

                def check_source() -> None:
                    if (
                        contract_path is not None
                        and InvoiceEvidenceAuthorization.load(contract_path, state_root=root)
                        != policy
                    ):
                        raise ValueError("Operator authorization changed.")
                    if _sha(Path(policy.source).read_bytes()) != policy.source_sha256:
                        raise ValueError("Primary issuer export changed before commit.")
                    for p_id, expected_sha in acquired_digests.items():
                        page_def = next(p for p in policy.supplemental_pages if p.page_id == p_id)
                        if _sha(Path(page_def.path).read_bytes()) != expected_sha:
                            raise ValueError(f"Supplemental page {p_id!r} changed before commit.")

                status, result_sha256 = _execute_reconciled_csv(
                    batch,
                    state_root=root,
                    source_authorization={
                        "version": "invoice_evidence_v2",
                        "authorization_sha256": contract_sha,
                        "source_sha256": policy.source_sha256,
                        "supplemental_digests": json.dumps(acquired_digests, sort_keys=True),
                        "issuer": policy.issuer,
                        "edition": policy.edition,
                    },
                    check_source=check_source,
                )
                return InvoiceEvidenceReceipt(
                    status="applied",
                    code="already_applied" if status == "already_applied" else "corrected",
                    reason="Evidence-backed batch applied and verified.",
                    release_mode=policy.release_mode,
                    digest=digest,
                    target_sha256=snapshot,
                    source_sha256=policy.source_sha256,
                    result_sha256=result_sha256,
                    cancelling_error_detected=cancelling_detected,
                    target_total=str(target_total),
                    reference_total=str(reference_total),
                    net_delta=str(net_delta),
                    abs_row_delta=str(abs_row_delta),
                    budget_used=budget_used,
                    budget_remaining=budget_remaining,
                    row_verdicts=tuple(verdicts),
                    acquisition_log=tuple(acquisition_log),
                    rule_suspensions=tuple(suspensions),
                    proof=proof.model_copy(update={"result_sha256": result_sha256}),
                )

            # row_scoped mode: leave target untouched; emit staged_output + held_output sidecars.
            staged_bytes, held_bytes = render_row_scoped_outputs(before, verdicts)
            staged_sha = _sha(staged_bytes)
            held_sha = _sha(held_bytes)
            proof = InvoiceEvidenceProofData(
                issuer=policy.issuer,
                edition=policy.edition,
                currency=policy.currency,
                amount_basis=policy.amount_basis,
                release_mode=policy.release_mode,
                issuer_sha256=policy.source_sha256,
                before_sha256=snapshot,
                result_sha256=staged_sha,
                held_sha256=held_sha,
                supplemental_digests=acquired_digests,
                repaired_keys=repaired_keys,
                preserved_keys=preserved_keys,
                held_keys=held_keys,
                cancelling_error_detected=cancelling_detected,
                net_delta=str(net_delta),
                abs_row_delta=str(abs_row_delta),
                rule_applications=tuple(rule_apps_proof),
                active_rules=policy.active_rules,
                reference_scores=policy.reference_scores,
                live_scores=policy.live_scores,
                psi_limit=policy.psi_limit,
            )
            if mode == "preview":
                return InvoiceEvidenceReceipt(
                    status="ready",
                    code="row_scoped_ready",
                    reason=f"Ready to stage {len(repaired_keys) + len(preserved_keys)} row(s) and hold {len(held_keys)} row(s).",
                    release_mode=policy.release_mode,
                    target_sha256=snapshot,
                    source_sha256=policy.source_sha256,
                    result_sha256=staged_sha,
                    held_sha256=held_sha,
                    cancelling_error_detected=cancelling_detected,
                    target_total=str(target_total),
                    reference_total=str(reference_total),
                    net_delta=str(net_delta),
                    abs_row_delta=str(abs_row_delta),
                    budget_used=budget_used,
                    budget_remaining=budget_remaining,
                    row_verdicts=tuple(verdicts),
                    acquisition_log=tuple(acquisition_log),
                    rule_suspensions=tuple(suspensions),
                    proof=proof,
                )

            assert policy.staged_output is not None and policy.held_output is not None
            staged_path = Path(policy.staged_output)
            held_path = Path(policy.held_output)
            atomic_write_bytes(staged_path, staged_bytes)
            atomic_write_bytes(held_path, held_bytes)
            if (
                _sha(staged_path.read_bytes()) != staged_sha
                or _sha(held_path.read_bytes()) != held_sha
            ):
                raise BatchOutcomeUnknownError("Sidecar readback mismatch after atomic write.")
            if _sha(target.read_bytes()) != snapshot:
                raise BatchOutcomeUnknownError(
                    "Original target unexpectedly changed during staging."
                )
            return InvoiceEvidenceReceipt(
                status="staged",
                code="row_scoped_staged",
                reason="Staged verified rows and held unresolved rows without mutating target.",
                release_mode=policy.release_mode,
                digest=_sha(proof.model_dump_json().encode()),
                target_sha256=snapshot,
                source_sha256=policy.source_sha256,
                result_sha256=staged_sha,
                held_sha256=held_sha,
                cancelling_error_detected=cancelling_detected,
                target_total=str(target_total),
                reference_total=str(reference_total),
                net_delta=str(net_delta),
                abs_row_delta=str(abs_row_delta),
                budget_used=budget_used,
                budget_remaining=budget_remaining,
                row_verdicts=tuple(verdicts),
                acquisition_log=tuple(acquisition_log),
                rule_suspensions=tuple(suspensions),
                proof=proof,
            )
    except BatchOutcomeUnknownError as exc:
        return InvoiceEvidenceReceipt(
            status="unresolved",
            code="interrupted",
            reason=str(exc),
            release_mode=policy.release_mode,
            digest=digest,
            target_sha256=snapshot,
        )
    except _ReconciliationError as exc:
        return InvoiceEvidenceReceipt(
            status="held",
            code=exc.code,
            reason=str(exc),
            release_mode=policy.release_mode,
            digest=digest,
            target_sha256=snapshot,
        )
    except (OSError, ValueError, csv.Error, SourceLockError) as exc:
        return InvoiceEvidenceReceipt(
            status="held",
            code="input_or_state_error",
            reason=str(exc),
            release_mode=policy.release_mode,
            digest=digest,
            target_sha256=snapshot,
        )
