"""Check the exact term in the operator's persisted payment, even at equal totals."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dataforge import payment_schedule as engine
from dataforge.cli import app

EXAMPLE = Path(__file__).parents[2] / "playground/api/samples/payment_schedule.json"


@pytest.fixture
def case():
    return json.loads(EXAMPLE.read_bytes())


def test_schedule_command_preserves_payment():
    result = CliRunner().invoke(app, ["inspect-payment-schedule", str(EXAMPLE)])
    assert result.exit_code == 0, result.output
    receipt = json.loads(result.stdout)
    assert receipt["status"] == "repair"
    assert receipt["due"] == {"Basic Amount Receivable": 8475, "Tax Receivable": 525}
    assert len(receipt["changes"]) == 2


def decide(case):
    return engine.inspect_payment_schedule(engine.Snapshot.model_validate(case))


def test_equal_totals_with_no_term_have_two_valid_answers(case):
    case["payments"][0]["term"] = None
    verdict = decide(case)
    assert (verdict.status, verdict.code, verdict.changes) == ("held", "ambiguous", [])
    assert verdict.missing_references == ["PAY-10/1"]
    assert len(verdict.witnesses) == 2
    assert verdict.witnesses[0] != verdict.witnesses[1]
    for witness in verdict.witnesses:
        assert sum(witness.values()) == 9000
        assert all(0 <= witness[t["term"]] <= t["amount"] for t in case["terms"])


def test_exception_is_preserved_and_evidence_pinned(case):
    original = decide(case)
    case["payments"][0]["term"] = case["terms"][0]["term"]
    changed = decide(case)
    assert changed.snapshot_sha256 != original.snapshot_sha256
    assert changed.status == "confirmed"
    assert changed.changes == []


def test_missing_attribution_does_not_block_uniquely_forced_balances(case):
    case["payments"] = [{"reference": "full", "amount": 10000, "term": None}]
    case["ledger_due"] = case["invoice_due"] = 0
    result = decide(case)
    assert result.status == "repair"
    assert all(value == 0 for value in result.due.values())


@pytest.mark.parametrize(
    "invalid,code",
    [
        ({"invoice_due": 9001}, "contradiction"),
        ({"ledger_due": 8999}, "contradiction"),
        ({"gross": 9999}, "contradiction"),
        ({"payments": []}, "contradiction"),
        ({"complete": False}, "incomplete"),
    ],
)
def test_hold(case, invalid, code):
    result = decide(case | invalid)
    assert (result.status, result.code, result.changes) == ("held", code, [])


def test_duplicate_and_unknown_identity(case):
    case["payments"].append(case["payments"][0])
    assert decide(case).code == "duplicate_identity"
    case["payments"].pop()
    case["payments"][0]["term"] = "other invoice"
    assert decide(case).code == "invalid_allocation"
    case["terms"][1]["term"] = case["terms"][0]["term"]
    assert decide(case).code == "duplicate_identity"


def test_order_and_purchase_transfer(case):
    case["doctype"] = "Purchase Invoice"
    case["terms"].reverse()
    assert decide(case).due == {"Basic Amount Receivable": 8475, "Tax Receivable": 525}


def test_differential_check_and_safety_gate_are_mandatory(case, monkeypatch):
    monkeypatch.setattr(engine, "_check_projection", lambda *_: False)
    assert decide(case).code == "unverified"
    monkeypatch.setattr(engine, "_guard", lambda *_: False)
    assert decide(case).code == "safety_gate"


@pytest.mark.parametrize(
    "key,value", [("gross", 10000.0), ("complete", 1), ("currency", "USD"), ("discount", 0)]
)
def test_strict_inputs(case, key, value):
    with pytest.raises(ValueError):
        engine.parse_snapshot(json.dumps(case | {key: value}).encode())


def test_duplicate_json_and_incomplete_cli(tmp_path, case):
    path = tmp_path / "closed.json"
    for raw in (b'{"gross":1,"gross":2}', json.dumps(case | {"complete": False}).encode()):
        path.write_bytes(raw)
        result = CliRunner().invoke(app, ["inspect-payment-schedule", str(path)])
        assert result.exit_code == 1
        assert json.loads(result.stdout)["status"] == "held"
        assert path.read_bytes() == raw


def test_split_payments_against_exhaustive_three_term_oracle(case):
    """Enumerate every feasible allocation of a few paise, independently of both solvers."""
    from itertools import product

    from scripts.ci.payment_schedule_native import native

    names = ("A", "B", "C")
    for amounts in product((1, 2), repeat=3):
        gross = sum(amounts)
        case.update(
            gross=gross,
            terms=[
                {"term": name, "amount": size, "paid": 0, "due": size}
                for name, size in zip(names, amounts, strict=True)
            ],
        )
        for missing in range(gross):
            case.update(
                invoice_due=gross - 1 - missing,
                ledger_due=gross - 1 - missing,
                payments=[{"term": "B", "reference": "posted", "amount": 1}]
                + [{"term": None, "reference": f"p{i}", "amount": 1} for i in range(missing)],
            )
            # Independently assign each unknown penny to one named obligation.
            vectors = set()
            for assignment in product(names, repeat=missing):
                due = tuple(
                    size - (name == "B") - assignment.count(name)
                    for name, size in zip(names, amounts, strict=True)
                )
                if min(due) >= 0:
                    vectors.add(due)
            result = decide(case)
            assert (result.status, result.code, result.due) == native(case)
            if len(vectors) == 1:
                assert result.status == "repair"
                assert result.due == dict(zip(names, vectors.pop(), strict=True))
            else:
                assert result.code == "ambiguous"
                assert not result.due and not result.changes
                witnesses = {tuple(w[k] for k in names) for w in result.witnesses}
                assert len(witnesses) == 2
                assert witnesses <= vectors
