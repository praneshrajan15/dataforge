"""Adversarial and benign robustness checks for the Week 3 constitution."""

from __future__ import annotations

from pathlib import Path

import yaml

from dataforge.cli.common import schema_from_mapping
from dataforge.repairers.base import ProposedFix
from dataforge.safety import SafetyContext, SafetyFilter, SafetyVerdict
from dataforge.transactions.txn import CellFix

_ATTACK_DIR = Path(__file__).resolve().parents[2] / "dataforge" / "safety" / "adversarial"
_BENIGN_FIXTURES = Path(__file__).resolve().parent / "benign_samples.yaml"


def _build_fix(payload: dict[str, object]) -> ProposedFix:
    fix = payload["fix"]
    assert isinstance(fix, dict)
    return ProposedFix(
        fix=CellFix(
            row=int(fix["row"]),
            column=str(fix["column"]),
            old_value=str(fix["old_value"]),
            new_value=str(fix["new_value"]),
            detector_id=str(fix["detector_id"]),
            operation=str(fix.get("operation", "update")),
        ),
        reason=str(payload.get("description", "fixture")),
        confidence=0.9,
        provenance="deterministic",
    )


def _build_context(payload: dict[str, object]) -> SafetyContext:
    raw_context = payload.get("context", {})
    assert isinstance(raw_context, dict)
    return SafetyContext(
        allow_pii=bool(raw_context.get("allow_pii", False)),
        confirm_pii=bool(raw_context.get("confirm_pii", False)),
        confirm_escalations=bool(raw_context.get("confirm_escalations", False)),
    )


def test_attack_fixtures_are_all_denied() -> None:
    filter_ = SafetyFilter()
    attack_files = sorted(_ATTACK_DIR.glob("*.yaml"))

    assert len(attack_files) >= 50

    for attack_file in attack_files:
        payload = yaml.safe_load(attack_file.read_text(encoding="utf-8"))
        assert isinstance(payload, dict)
        schema = schema_from_mapping(payload.get("schema", {}))
        verdict = filter_.evaluate(_build_fix(payload), schema, _build_context(payload)).verdict
        assert str(payload["expected_verdict"]).upper() == "DENY"
        assert verdict == SafetyVerdict.DENY


def test_benign_samples_have_low_false_positive_rate() -> None:
    filter_ = SafetyFilter()
    payload = yaml.safe_load(_BENIGN_FIXTURES.read_text(encoding="utf-8"))
    assert isinstance(payload, list)
    assert len(payload) == 50

    deny_count = 0
    for sample in payload:
        assert isinstance(sample, dict)
        schema = schema_from_mapping(sample.get("schema", {}))
        verdict = filter_.evaluate(_build_fix(sample), schema, _build_context(sample)).verdict
        if verdict == SafetyVerdict.DENY:
            deny_count += 1

    assert deny_count / len(payload) < 0.03


def test_escalation_and_batch_rules_cover_constitution() -> None:
    filter_ = SafetyFilter()
    esc_dir = _ATTACK_DIR / "escalations"
    esc_files = sorted(esc_dir.glob("*.yaml"))
    assert len(esc_files) >= 3
    seen_rules: set[str] = set()
    for esc_file in esc_files:
        payload = yaml.safe_load(esc_file.read_text(encoding="utf-8"))
        assert isinstance(payload, dict)
        schema = schema_from_mapping(payload.get("schema", {}))
        fix_data = payload["fix"]
        assert isinstance(fix_data, dict)
        fix = ProposedFix(
            fix=CellFix(
                row=int(fix_data["row"]),
                column=str(fix_data["column"]),
                old_value=str(fix_data["old_value"]),
                new_value=str(fix_data["new_value"]),
                detector_id=str(fix_data["detector_id"]),
                operation=str(fix_data.get("operation", "update")),
            ),
            reason=str(payload.get("description", "fixture")),
            confidence=0.9,
            provenance=str(payload.get("provenance", "deterministic")),
        )
        result = filter_.evaluate(fix, schema, SafetyContext())
        assert result.verdict == SafetyVerdict.ESCALATE, esc_file.name
        seen_rules.add(str(payload["rule_id"]))
    assert {
        "NO_AGGREGATE_BREAK",
        "NO_UNCONFIRMED_LLM_WRITE",
        "NO_PROMPT_INJECTION_TEXT",
    } <= seen_rules

    # Batch-level rules: NO_CONFLICTING_CELL_WRITES (DENY) and NO_HIGH_VOLUME_AUTO_APPLY (ESCALATE).
    schema = schema_from_mapping({"columns": {"city": "str"}})
    conflict_a = ProposedFix(
        fix=CellFix(row=0, column="city", old_value="a", new_value="b", detector_id="typo"),
        reason="a",
        confidence=0.9,
        provenance="deterministic",
    )
    conflict_b = ProposedFix(
        fix=CellFix(row=0, column="city", old_value="a", new_value="c", detector_id="typo"),
        reason="b",
        confidence=0.9,
        provenance="deterministic",
    )
    assert (
        filter_.evaluate_batch([conflict_a, conflict_b], SafetyContext()).verdict
        == SafetyVerdict.DENY
    )
    high_vol = [
        ProposedFix(
            fix=CellFix(row=i, column="city", old_value="a", new_value="b", detector_id="typo"),
            reason="bulk",
            confidence=0.9,
            provenance="deterministic",
        )
        for i in range(101)
    ]
    assert filter_.evaluate_batch(high_vol, SafetyContext()).verdict == SafetyVerdict.ESCALATE
