"""Lifecycle engine for guarded_repair_rule_v1 (no eval, no arbitrary code).

Implements the TabClean-inspired propose -> differential verify -> held-out
conformal certify -> deterministic execute -> auto-suspend lifecycle over five
closed, typed repair templates.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import TYPE_CHECKING, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dataforge.conformal import (
    ABSTAIN_THRESHOLD,
    LabeledSample,
    certification_reason,
    certify_threshold,
    population_stability_index,
)
from dataforge.evidence.conformal_policy import DEFAULT_CONFORMAL_GRID

if TYPE_CHECKING:
    from dataforge.verifier.differential import DifferentialResult
    from dataforge.verifier.schema import Schema

RuleTemplate = Literal[
    "minor_to_major_scale",
    "gross_net_reconcile",
    "fx_convert_dated",
    "vendor_alias_map",
    "cutoff_revision_select",
]
RuleStatus = Literal["candidate", "active", "suspended", "revoked"]

ALLOWED_RULE_TEMPLATES: tuple[RuleTemplate, ...] = (
    "minor_to_major_scale",
    "gross_net_reconcile",
    "fx_convert_dated",
    "vendor_alias_map",
    "cutoff_revision_select",
)

_DIGEST = r"^[0-9a-f]{64}$"
_IDENTITY_COLUMNS = frozenset({"invoice_id", "currency", "revision"})
_INT_MINOR = re.compile(r"^[0-9]+$")


class GuardedRule(BaseModel):
    """A strictly typed, immutable, revocable tabular repair rule."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal["guarded_repair_rule_v1"] = "guarded_repair_rule_v1"
    rule_id: str = Field(min_length=1, max_length=100)
    template: RuleTemplate
    target_column: str = Field(min_length=1, max_length=64)
    scope_predicate: dict[str, str] = Field(default_factory=dict)
    allow_global_scope: bool = False
    parameters: dict[str, str] = Field(default_factory=dict)
    mapping: dict[str, str] = Field(default_factory=dict)
    evidence_id: str = Field(min_length=1, max_length=128)
    source_basis: str | None = None
    target_basis: str | None = None
    calibration_digest: str | None = Field(default=None, pattern=_DIGEST)
    expires_edition: str = Field(min_length=1, max_length=64)
    psi_limit: float = Field(default=0.25, gt=0.0)
    status: RuleStatus = "candidate"

    @model_validator(mode="after")
    def validate_template(self) -> Self:
        if not self.scope_predicate and not self.allow_global_scope:
            raise ValueError("Provide a scope_predicate or explicitly set allow_global_scope=True.")
        if self.target_column in _IDENTITY_COLUMNS and not (
            self.template == "fx_convert_dated" and self.target_column == "amount"
        ):
            raise ValueError("Rules may not mutate invoice identity columns directly.")
        if self.template == "minor_to_major_scale":
            if self.parameters.get("divisor") != "100":
                raise ValueError("minor_to_major_scale requires parameters['divisor'] == '100'.")
            if not self.source_basis or not self.target_basis:
                raise ValueError("minor_to_major_scale requires source_basis and target_basis.")
        elif self.template == "gross_net_reconcile":
            direction = self.parameters.get("direction")
            if direction not in ("net_to_gross", "gross_to_net"):
                raise ValueError(
                    "gross_net_reconcile direction must be 'net_to_gross' or 'gross_to_net'."
                )
            rate = _parse_decimal(self.parameters.get("tax_rate", ""))
            if rate < Decimal("0") or rate >= Decimal("1"):
                raise ValueError("tax_rate must be in [0, 1).")
            if not self.source_basis or not self.target_basis:
                raise ValueError("gross_net_reconcile requires source_basis and target_basis.")
        elif self.template == "fx_convert_dated":
            for key in ("from_currency", "to_currency", "rate", "effective_cutoff"):
                if not self.parameters.get(key):
                    raise ValueError(f"fx_convert_dated requires parameters[{key!r}].")
            if _parse_decimal(self.parameters["rate"]) <= Decimal("0"):
                raise ValueError("fx_convert_dated rate must be positive.")
        elif self.template == "vendor_alias_map":
            if not self.mapping or len(self.mapping) > 256:
                raise ValueError("vendor_alias_map requires 1..256 alias entries.")
            if any(not k or not v for k, v in self.mapping.items()):
                raise ValueError("vendor_alias_map aliases and targets must be non-empty.")
        elif self.template == "cutoff_revision_select":
            allowed = self.parameters.get("allowed_revisions", "")
            if not [item.strip() for item in allowed.split(",") if item.strip()]:
                raise ValueError("cutoff_revision_select requires non-empty allowed_revisions.")
        if self.status == "active" and self.calibration_digest is None:
            raise ValueError("Active rules require a calibration_digest.")
        return self

    def canonical_digest(self) -> str:
        raw = json.dumps(
            self.model_dump(mode="json", exclude={"status", "calibration_digest"}),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


class RuleCertification(BaseModel):
    """Result of disjoint held-out conformal certification for a candidate rule."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    rule_id: str
    certified: bool
    threshold: float
    calibration_digest: str
    sample_count: int
    reason: str | None = None


class RuleApplication(BaseModel):
    """Audit record of one deterministic rule transform applied to one row."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    row_index: int
    rule_id: str
    calibration_digest: str
    column: str
    old_value: str
    new_value: str
    currency_update: str | None = None


class RuleSuspensionEvent(BaseModel):
    """Immediate auto-suspension record emitted on contradiction or PSI drift."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    rule_id: str
    reason: Literal["authoritative_contradiction", "psi_drift", "expired_edition"]
    detail: str


class RuleBatchResult(BaseModel):
    """Deterministic execution summary across a batch of invoice rows."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    applications: tuple[RuleApplication, ...]
    suspensions: tuple[RuleSuspensionEvent, ...]
    updated_rules: tuple[GuardedRule, ...]


def _parse_decimal(raw: str) -> Decimal:
    try:
        value = Decimal(raw.replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal value: {raw!r}") from exc
    if not value.is_finite():
        raise ValueError(f"Non-finite decimal value: {raw!r}")
    return value


def _format_major(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN))


def _row_matches_scope(row: Mapping[str, str], predicate: Mapping[str, str]) -> bool:
    return all(row.get(col) == expected for col, expected in predicate.items())


def _transform_row(rule: GuardedRule, row: Mapping[str, str]) -> tuple[str, str | None] | None:
    """Apply one typed rule template to a single row, returning (new_value, new_currency)."""
    current = row.get(rule.target_column)
    if current is None:
        return None
    if rule.template == "minor_to_major_scale":
        if _INT_MINOR.fullmatch(current) is None:
            return None
        return _format_major(Decimal(current) / Decimal("100")), None
    if rule.template == "gross_net_reconcile":
        amount = _parse_decimal(current)
        if amount < Decimal("0"):
            return None
        rate = _parse_decimal(rule.parameters["tax_rate"])
        if rule.parameters["direction"] == "net_to_gross":
            adjusted = amount * (Decimal("1") + rate)
        else:
            adjusted = amount / (Decimal("1") + rate)
        return _format_major(adjusted), None
    if rule.template == "fx_convert_dated":
        if row.get("currency") != rule.parameters["from_currency"]:
            return None
        amount = _parse_decimal(current)
        if amount < Decimal("0"):
            return None
        converted = amount * _parse_decimal(rule.parameters["rate"])
        return _format_major(converted), rule.parameters["to_currency"]
    if rule.template == "vendor_alias_map":
        mapped = rule.mapping.get(current)
        return (mapped, None) if mapped is not None and mapped != current else None
    allowed = {
        item.strip() for item in rule.parameters["allowed_revisions"].split(",") if item.strip()
    }
    if current in allowed:
        return None
    return None


def certify_rule(
    rule: GuardedRule,
    heldout_outcomes: Sequence[LabeledSample],
    *,
    alpha: float = 0.05,
    delta: float = 0.05,
    min_support: int = 30,
) -> RuleCertification:
    """Certify a candidate rule on a disjoint held-out calibration slice."""
    payload = json.dumps(
        {"rule_digest": rule.canonical_digest(), "outcomes": list(heldout_outcomes)},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    calib_digest = hashlib.sha256(payload).hexdigest()
    threshold = certify_threshold(
        heldout_outcomes,
        alpha=alpha,
        delta=delta,
        min_support=min_support,
        grid=DEFAULT_CONFORMAL_GRID,
        prune_infeasible=True,
    )
    if threshold is None:
        reason = certification_reason(
            heldout_outcomes,
            alpha=alpha,
            delta=delta,
            min_support=min_support,
            grid=DEFAULT_CONFORMAL_GRID,
            prune_infeasible=True,
        )
        return RuleCertification(
            rule_id=rule.rule_id,
            certified=False,
            threshold=ABSTAIN_THRESHOLD,
            calibration_digest=calib_digest,
            sample_count=len(heldout_outcomes),
            reason=reason or "uncertified",
        )
    return RuleCertification(
        rule_id=rule.rule_id,
        certified=True,
        threshold=threshold,
        calibration_digest=calib_digest,
        sample_count=len(heldout_outcomes),
        reason=None,
    )


def verify_rule_differential(
    rule: GuardedRule,
    sample_rows: Sequence[Mapping[str, str]],
    schema: Schema,
) -> DifferentialResult:
    """Cross-check candidate rule outputs through SMTVerifier + DirectVerifier fail-closed."""
    import pandas as pd

    from dataforge.repairers.base import ProposedFix
    from dataforge.transactions.txn import CellFix
    from dataforge.verifier.differential import differential_verify

    frame = pd.DataFrame(list(sample_rows))
    fixes: list[ProposedFix] = []
    for index, row in enumerate(sample_rows):
        if not _row_matches_scope(row, rule.scope_predicate):
            continue
        transformed = _transform_row(rule, row)
        if transformed is None:
            continue
        new_value, _ = transformed
        old_value = row[rule.target_column]
        if new_value == old_value:
            continue
        fixes.append(
            ProposedFix(
                fix=CellFix(
                    row=index,
                    column=rule.target_column,
                    old_value=old_value,
                    new_value=new_value,
                    detector_id=f"guarded_rule:{rule.rule_id}",
                ),
                reason=f"template={rule.template},evidence={rule.evidence_id}",
                confidence=1.0,
                provenance="external",
            )
        )
    return differential_verify(frame, fixes, schema)


def suspend_rule(rule: GuardedRule) -> GuardedRule:
    """Return an immutable suspended copy of ``rule``."""
    return rule.model_copy(update={"status": "suspended"})


def apply_rules(
    rows: Sequence[Mapping[str, str]],
    rules: Sequence[GuardedRule],
    *,
    current_edition: str,
    authoritative_values: Mapping[tuple[str, str, str], Decimal] | None = None,
    reference_scores: Sequence[float] = (),
    live_scores: Sequence[float] = (),
) -> RuleBatchResult:
    """Execute active guarded rules deterministically and auto-suspend on drift or conflict.

    If any output of a rule contradicts an authoritative issuer amount for the
    same ``(invoice_id, currency, revision)``, **all** proposals from that rule
    in the current batch are discarded and the rule transitions to ``suspended``.
    """
    psi = (
        population_stability_index(reference_scores, live_scores)
        if reference_scores and live_scores
        else 0.0
    )
    applications: list[RuleApplication] = []
    suspensions: list[RuleSuspensionEvent] = []
    updated_rules: list[GuardedRule] = []
    claimed_cells: set[tuple[int, str]] = set()

    for rule in rules:
        if rule.status != "active":
            updated_rules.append(rule)
            continue
        if current_edition > rule.expires_edition:
            suspensions.append(
                RuleSuspensionEvent(
                    rule_id=rule.rule_id,
                    reason="expired_edition",
                    detail=f"edition {current_edition} > expires_edition {rule.expires_edition}",
                )
            )
            updated_rules.append(suspend_rule(rule))
            continue
        if reference_scores and live_scores and psi > rule.psi_limit:
            suspensions.append(
                RuleSuspensionEvent(
                    rule_id=rule.rule_id,
                    reason="psi_drift",
                    detail=f"psi={psi:.4f} > limit={rule.psi_limit:.4f}",
                )
            )
            updated_rules.append(suspend_rule(rule))
            continue

        assert rule.calibration_digest is not None
        rule_apps: list[RuleApplication] = []
        contradiction: str | None = None
        for index, row in enumerate(rows):
            if (index, rule.target_column) in claimed_cells:
                continue
            if not _row_matches_scope(row, rule.scope_predicate):
                continue
            try:
                transformed = _transform_row(rule, row)
            except ValueError as exc:
                contradiction = f"transform_error row={index}: {exc}"
                break
            if transformed is None:
                continue
            new_value, new_currency = transformed
            old_value = row[rule.target_column]
            if new_value == old_value and new_currency is None:
                continue
            if authoritative_values is not None and rule.target_column == "amount":
                key = (
                    row.get("invoice_id", ""),
                    new_currency or row.get("currency", ""),
                    row.get("revision", ""),
                )
                if key in authoritative_values:
                    expected_amount = authoritative_values[key]
                    if _parse_decimal(new_value) != expected_amount:
                        contradiction = (
                            f"key={key}: rule={new_value} != authoritative={expected_amount}"
                        )
                        break
            rule_apps.append(
                RuleApplication(
                    row_index=index,
                    rule_id=rule.rule_id,
                    calibration_digest=rule.calibration_digest,
                    column=rule.target_column,
                    old_value=old_value,
                    new_value=new_value,
                    currency_update=new_currency,
                )
            )

        if contradiction is not None:
            suspensions.append(
                RuleSuspensionEvent(
                    rule_id=rule.rule_id,
                    reason="authoritative_contradiction",
                    detail=contradiction,
                )
            )
            updated_rules.append(suspend_rule(rule))
            continue

        for app in rule_apps:
            claimed_cells.add((app.row_index, app.column))
        applications.extend(rule_apps)
        updated_rules.append(rule)

    return RuleBatchResult(
        applications=tuple(applications),
        suspensions=tuple(suspensions),
        updated_rules=tuple(updated_rules),
    )
