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


CAPTURE = Path(__file__).parents[1] / "fixtures/payment_schedule/erpnext"


def test_same_invoice_block_is_separate_from_wrong_control_amount():
    from scripts.ci.payment_schedule_readback import readback

    root = CAPTURE.parent / "bound"
    observed = readback(root)
    assert observed == json.loads((root / "result.json").read_bytes())
    assert observed["target_blocked"] == "existing_payment_entry"
    assert observed["release"] is False and observed["request_matches"] is False


def test_replay_captured_schedule_decisions_and_release():
    from scripts.ci.payment_schedule_readback import readback

    evaluated = readback(CAPTURE)
    assert evaluated == json.loads((CAPTURE / "result.json").read_bytes())
    assert evaluated["selector_verified"] and evaluated["recovery_verified"]
    assert not evaluated["request_matches"] and not evaluated["release"]
    for kind in ("sales", "purchase"):
        report = json.loads((CAPTURE / f"{kind}.json").read_bytes())
        decision = decide(report["snapshot"])
        assert decision.status == "repair"
        assert decision.due == dict(report["arms"]["dataforge"]["applied"]["selector"])
        assert decision.due == dict(report["arms"]["native"]["applied"]["selector"])
        # A valid solver must also leave the delivered, persisted image alone.
        after = report["arms"]["dataforge"]["events"][0]["after"]
        assert decide(after).status == "confirmed"


@pytest.mark.parametrize(
    "filename,path,replacement,problem",
    [
        (
            "sales",
            ("arms", "dataforge", "applied", "selector"),
            [["Total", 9000]],
            "operator readback",
        ),
        ("purchase", ("arms", "dataforge", "restored", "terms", 1, 3), 525, "incomplete rollback"),
        (
            "sales",
            ("arms", "native", "events", 1, "after", "payments", 0, "term"),
            None,
            "journal event",
        ),
        ("sales", ("arms", "dataforge", "journal_head"), "0" * 64, "journal head"),
        ("purchase", ("arms", "native", "retry_writes"), 1, "repeat write"),
        ("sales", ("arms", "dataforge", "wrong_balanced_proposal_held"), False, "wrong_balanced"),
        (
            "purchase",
            ("arms", "native", "recovery_conflict_held", "terms", 0, 3),
            8475,
            "concurrent edit",
        ),
        ("request", ("release",), True, "false release"),
        ("reverse", ("both_cancelled", "outstanding"), 9000, "payment cancelled first"),
    ],
)
def test_reject_changed_receipts(tmp_path, filename, path, replacement, problem):
    from shutil import copytree

    from scripts.ci.payment_schedule_readback import readback

    root = copytree(CAPTURE, tmp_path / "capture")
    file = root / f"{filename}.json"
    record = json.loads(file.read_bytes())
    target = record
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = replacement
    file.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match=problem):
        readback(root)


def test_request_control_is_discriminating(tmp_path):
    from shutil import copytree

    from scripts.ci.payment_schedule_readback import readback

    root = copytree(CAPTURE, tmp_path / "counterfactual")
    file = root / "request.json"
    request = json.loads(file.read_bytes())
    request.update(unsent_request=request["first_due"], release=True)
    file.write_text(json.dumps(request), encoding="utf-8")
    # A blanket refusal would also pass the observed negative case.
    assert readback(root)["request_matches"] is True
    assert readback(root)["release"] is False
    other = json.loads((CAPTURE.parent / "prevention/request-70342/request.json").read_bytes())
    other["release"] = other.pop("amount_matches")
    file.write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(ValueError, match="mixed"):
        readback(root)


def test_only_bound_same_invoice_draft_can_clear_release(tmp_path):
    from scripts.ci.payment_schedule_readback import bind, readback

    def get(name):
        return json.loads((CAPTURE / f"{name}.json").read_bytes())

    def put(name, payload):
        (tmp_path / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")

    rev = dict(get("revisions"), instance="sandbox", attempt="1")
    put("revisions", rev)
    for name in ("native", "sales", "purchase", "reverse", "request"):
        data = get(name)
        if name == "request":
            data.update(invoice="control", unsent_request=10000, release=True)
        if name == "sales":
            data["draft"] = {
                "invoice": data["snapshot"]["invoice"],
                "term": "Tax Receivable",
                "amount": 525,
                "submitted": False,
                "observed": data["arms"]["dataforge"]["applied"],
            }
        put(name, bind(name, data, rev))
    assert readback(tmp_path)["release"] is True
    for key in ("attempt", "instance", "candidate", "run", "erpnext", "payments", "frappe"):
        put(
            "request",
            bind("request", dict(get("request"), invoice="control"), {**rev, key: "other"}),
        )
        with pytest.raises(ValueError, match="binding"):
            readback(tmp_path)
    put(
        "request",
        bind(
            "request",
            dict(get("request"), invoice="control", unsent_request=10000, release=True),
            rev,
        ),
    )
    sales = json.loads((tmp_path / "sales.json").read_bytes())
    sales.pop("binding")
    sales["draft"].update(blocked="existing_payment_entry", amount=None)
    put("sales", bind("sales", sales, rev))
    assert readback(tmp_path)["release"] is False
    assert readback(tmp_path)["target_blocked"] == "existing_payment_entry"
    sales["draft"]["observed"] = sales["before"]
    put("sales", bind("sales", sales, rev))
    with pytest.raises(ValueError, match="wrong subject"):
        readback(tmp_path)


def test_upstream_controls_separate_prevention_from_request_amount():
    """Cross-check the archived upstream observations, including the failed precondition."""
    controls = CAPTURE.parent / "prevention"
    for name in ("current", "journal-57973", "request-70342"):
        folder = controls / name
        capture = json.loads((folder / "cancellation.json").read_bytes())
        assert capture["payment"] == [["Tax Receivable", 1000]]
        assert capture["stored"] == capture["selector"]
        assert sum(due for _, due in capture["stored"]) == capture["invoice_due"] == 9000
        respects_payment = capture["selector"] == [
            ["Basic Amount Receivable", 8475],
            ["Tax Receivable", 525],
        ]
        assert capture["preserved"] is respects_payment
        assert respects_payment == (name == "journal-57973")
        if name == "journal-57973":
            # No draft amount exists for this job. Never count it as a success.
            assert not (folder / "request.json").exists()
            failure = (folder / "request-assertion.txt").read_text(encoding="utf-8")
            assert "FAIL: test_payment_request" in failure
            assert "[50000, 50000] != [10000, 50000]" in failure
        else:
            request = json.loads((folder / "request.json").read_bytes())
            assert request["submitted"] is False
            assert request["first_due"] == 10000
            assert request["unsent_request"] == (10000 if name == "request-70342" else 50000)
            assert request["amount_matches"] == (request["first_due"] == request["unsent_request"])
            for field in ("run", "erpnext", "frappe", "payments"):
                assert request[field] == capture[field]
