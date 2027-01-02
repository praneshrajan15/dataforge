"""Unit tests for typed guarded_repair_rule_v1 lifecycle and auto-suspension."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from dataforge.rules import (
    ALLOWED_RULE_TEMPLATES,
    GuardedRule,
    apply_rules,
    certify_rule,
    verify_rule_differential,
)
from dataforge.verifier.schema import DomainBound, Schema


def _minor_scale_rule(*, status: str = "candidate", calib: str | None = None) -> GuardedRule:
    return GuardedRule(
        rule_id="usd-cents-to-dollars",
        template="minor_to_major_scale",
        target_column="amount",
        scope_predicate={"amount_basis": "gross_total_usd_minor"},
        parameters={"divisor": "100"},
        evidence_id="notice-basis-001",
        source_basis="gross_total_usd_minor",
        target_basis="gross_total_usd_major",
        calibration_digest=calib,
        expires_edition="2026-12-r9",
        status=status,  # type: ignore[arg-type]
    )


def test_rejects_identity_mutation_and_active_without_calibration() -> None:
    with pytest.raises(ValueError, match="identity"):
        GuardedRule(
            rule_id="bad-id",
            template="vendor_alias_map",
            target_column="invoice_id",
            scope_predicate={"issuer": "billing"},
            mapping={"A": "B"},
            evidence_id="ev-1",
            expires_edition="2026-12-r9",
        )
    with pytest.raises(ValueError, match="calibration_digest"):
        _minor_scale_rule(status="active", calib=None)


def test_certify_and_differential_verify_minor_scale_rule() -> None:
    candidate = _minor_scale_rule()
    cert_small = certify_rule(candidate, [(0.95, True)] * 10, alpha=0.05, delta=0.05)
    assert cert_small.certified is False

    cert_ok = certify_rule(candidate, [(0.95, True)] * 65, alpha=0.05, delta=0.05)
    assert cert_ok.certified is True

    schema = Schema(
        columns={"invoice_id": "str", "amount": "float", "amount_basis": "str"},
        domain_bounds=(DomainBound(column="amount", min_value=0.0),),
    )
    rows = [
        {"invoice_id": "INV-1", "amount": "12500", "amount_basis": "gross_total_usd_minor"},
    ]
    diff = verify_rule_differential(candidate, rows, schema)
    assert diff.agreement is True
    assert diff.verdict.value == "accept"


def test_auto_suspends_on_authoritative_contradiction_and_psi_drift() -> None:
    rule = _minor_scale_rule(status="active", calib="a" * 64)
    rows = [
        {
            "invoice_id": "INV-1",
            "currency": "USD",
            "revision": "1",
            "amount": "12500",
            "amount_basis": "gross_total_usd_minor",
        }
    ]
    contradicted = apply_rules(
        rows,
        [rule],
        current_edition="2026-12-r1",
        authoritative_values={("INV-1", "USD", "1"): Decimal("250.00")},
    )
    assert contradicted.applications == ()
    assert len(contradicted.suspensions) == 1
    assert contradicted.suspensions[0].reason == "authoritative_contradiction"
    assert contradicted.updated_rules[0].status == "suspended"

    drifted = apply_rules(
        rows,
        [rule],
        current_edition="2026-12-r1",
        reference_scores=[0.95] * 40,
        live_scores=[0.1] * 40,
    )
    assert drifted.applications == ()
    assert len(drifted.suspensions) == 1
    assert drifted.suspensions[0].reason == "psi_drift"
    assert drifted.updated_rules[0].status == "suspended"


def test_cutoff_revision_select_is_unloadable() -> None:
    """Withdrawn until a revision select can run without mutating identity columns."""
    assert "cutoff_revision_select" not in ALLOWED_RULE_TEMPLATES
    with pytest.raises(ValidationError, match="cutoff_revision_select"):
        GuardedRule(
            rule_id="cutoff-r7",
            template="cutoff_revision_select",  # type: ignore[arg-type]
            target_column="amount",
            scope_predicate={"issuer": "billing"},
            parameters={
                "key_columns": "invoice_id,currency",
                "revision_column": "revision",
                "allowed_revisions": "R7",
            },
            evidence_id="notice-cutoff-1",
            expires_edition="2026-12-r9",
        )


def test_rule_psi_limit_rejects_nonfinite_values() -> None:
    with pytest.raises(ValidationError, match="finite"):
        GuardedRule(
            rule_id="cents-fix",
            template="minor_to_major_scale",
            target_column="amount",
            scope_predicate={"amount_basis": "gross_total_usd_minor"},
            parameters={"divisor": "100"},
            evidence_id="notice-1",
            source_basis="gross_total_usd_minor",
            target_basis="gross_total_usd_major",
            calibration_digest="b" * 64,
            expires_edition="2026-12-r9",
            status="active",
            psi_limit=float("inf"),
        )


def test_fx_convert_dated_emits_target_currency() -> None:
    rule = GuardedRule(
        rule_id="eur-usd",
        template="fx_convert_dated",
        target_column="amount",
        scope_predicate={"currency": "EUR"},
        parameters={
            "from_currency": "EUR",
            "to_currency": "USD",
            "rate": "1.10",
            "effective_cutoff": "2026-12-31",
        },
        evidence_id="fx-notice-1",
        calibration_digest="c" * 64,
        expires_edition="2026-12-r9",
        status="active",
    )
    rows = [
        {
            "invoice_id": "INV-1",
            "currency": "EUR",
            "revision": "1",
            "amount": "100.00",
        }
    ]
    batch = apply_rules(rows, [rule], current_edition="2026-12-r1")
    assert len(batch.applications) == 1
    application = batch.applications[0]
    assert application.new_value == "110.00"
    assert application.currency_update == "USD"
