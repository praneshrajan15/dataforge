"""Bank descriptions and the payees selected in the ledger are distinct facts."""

import json

import pytest
from typer.testing import CliRunner

from dataforge.cli import app
from dataforge.duplicate_import import decide, parse
from dataforge.safety.filter import SafetyFilter, SafetyResult, SafetyVerdict
from scripts.ci.actual.corpus import sample
from scripts.ci.actual.ordinary import ordinary
from scripts.ci.actual.policies import match


def pair():
    data = sample("split-note")
    data["version"] = "actual_pair_v2"
    for row, origin in zip(data["rows"], data["origins"], strict=True):
        initial = {"id": "local-" + row["id"], "name": "Corner Store"}
        row["local_payee"] = initial.copy()
        row["inherited_payees"] = {c["id"]: initial.copy() for c in row["splits"]}
        origin["initial_payee"] = initial.copy()
    return data


def inspect_pair(data):
    decision = decide(parse(json.dumps(data).encode()))
    assert decision["version"] == "actual_decision_v2"
    assert ordinary(data) == (decision["decision"], decision["proposal"])
    return decision


def select_payee(row, payee):
    row["local_payee"] = payee
    row["payee_choice"] = payee.copy()


@pytest.mark.parametrize("edit", [None, 0, 1])
def test_intended_payee_and_split_survive_independent_of_order(edit):
    data = pair()
    initial = inspect_pair(data)
    intended = {"id": "local-a", "name": "Corner Store"}
    if edit is not None:
        intended = {"id": "p3", "name": "South Market"}
        select_payee(data["rows"][edit], intended)
    result = inspect_pair(data)
    assert result["decision"] == "repair"
    assert result["proposal"] == {
        "keep": "a",
        "drop": "b",
        "amount": -3000,
        "payee": intended,
        "split_payees": {c["id"]: intended["id"] for c in data["rows"][0]["splits"]},
        "notes": "Weekend shop",
        "category": None,
        "splits": data["rows"][0]["splits"],
    }
    assert (result["snapshot_sha256"] == initial["snapshot_sha256"]) == (edit is None)
    data["rows"].reverse()
    assert inspect_pair(data)["proposal"] == result["proposal"]
    data["origins"].reverse()
    assert inspect_pair(data)["proposal"] == result["proposal"]


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("alias", "ambiguous_payee_change"),
        ("rename", "ambiguous_payee_change"),
        ("unknown", "missing_payee_evidence"),
        ("no_origin_name", "missing_payee_evidence"),
        ("clear", "missing_payee_evidence"),
        ("conflict", "conflicting_payees"),
        ("same_display", "conflicting_payees"),
        ("different_start", "initial_payee_mismatch"),
        ("copy", "unknown_origin"),
        ("protected", "unsupported_or_changed_purchase"),
    ],
)
def test_payee_holds_do_not_erase_evidence(case, reason):
    data = pair()
    a, b = data["rows"]
    if case == "alias":
        select_payee(b, {"id": "new-id", "name": "Corner Store"})
    elif case == "rename":
        select_payee(b, {"id": "local-b", "name": "New name"})
    elif case == "unknown":
        del b["local_payee"]
    elif case == "no_origin_name":
        del data["origins"][1]["initial_payee"]
    elif case == "clear":
        b["local_payee"] = None
    elif case in ("conflict", "same_display"):
        select_payee(a, {"id": "x", "name": "Market"})
        select_payee(b, {"id": "y", "name": "Market" if case == "same_display" else "Deli"})
    elif case == "different_start":
        data["origins"][1]["initial_payee"]["name"] = "Different"
    elif case == "copy":
        data["origins"].pop()
    elif case == "protected":
        b["protected"] = True
    result = inspect_pair(data)
    assert result["decision"] == "hold"
    assert result["reason"] == reason
    assert result["proposal"] is None


def test_v1_cannot_silently_discard_payee_evidence():
    data = pair()
    data["version"] = "actual_pair_v1"
    with pytest.raises(ValueError):
        parse(json.dumps(data).encode())
    data = sample("split-note")
    data["rows"][0]["payee_choice"] = None
    with pytest.raises(ValueError):
        parse(json.dumps(data).encode())
    assert ordinary(data) == ("hold", None)
    old = decide(parse(json.dumps(sample("split-note")).encode()))
    assert old["version"] == "actual_decision_v1"
    assert "payee" not in old["proposal"]


def test_matching_assignments_are_preserved():
    data = pair()
    for row in data["rows"]:
        select_payee(row, {"id": "p3", "name": "South Market"})
    assert inspect_pair(data)["proposal"]["payee"] == {"id": "p3", "name": "South Market"}


@pytest.mark.parametrize("case", ["missing", "wrong_name", "wrong_id", "reverted", "wrong_row"])
def test_changed_assignment_alone_cannot_identify_the_editors_choice(case):
    data = pair()
    a, b = data["rows"]
    select_payee(b, {"id": "p3", "name": "South Market"})
    control = inspect_pair(data)
    if case == "missing":
        del b["payee_choice"]
    elif case == "wrong_name":
        b["payee_choice"]["name"] = "Another Market"
    elif case == "wrong_id":
        b["payee_choice"]["id"] = "another"
    elif case == "reverted":
        b["local_payee"] = data["origins"][1]["initial_payee"]
    elif case == "wrong_row":
        a["payee_choice"] = b.pop("payee_choice")
    held = inspect_pair(data)
    assert held["decision"] == "hold"
    assert held["reason"] == "unconfirmed_payee_choice"
    assert held["proposal"] is None
    assert held["snapshot_sha256"] != control["snapshot_sha256"]


def test_payee_change_cannot_bypass_filter_or_use_deletion_only_path(monkeypatch):
    data = pair()
    data["rows"][0]["splits"] = []
    data["rows"][0]["inherited_payees"] = {}
    data["rows"][1]["notes"] = None
    select_payee(data["rows"][1], {"id": "p3", "name": "South Market"})
    assert inspect_pair(data)["proposal"]["payee"]["id"] == "p3"
    with pytest.raises(ValueError):
        match(data)
    original = SafetyFilter.evaluate

    def reject_payee(self, change, schema, context):
        if change.fix.column == "payee":
            return SafetyResult(verdict=SafetyVerdict.DENY, reason="test policy")
        return original(self, change, schema, context)

    monkeypatch.setattr(SafetyFilter, "evaluate", reject_payee)
    result = decide(parse(json.dumps(data).encode()))
    assert result["reason"] == "safety_gate"
    assert result["proposal"] is None


def test_payee_inspector_is_read_only(tmp_path):
    path = tmp_path / "pair.json"
    data = pair()
    select_payee(data["rows"][1], {"id": "p3", "name": "South Market"})
    payload = json.dumps(data).encode()
    path.write_bytes(payload)
    result = CliRunner().invoke(app, ["inspect-duplicate-import", str(path)])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["proposal"]["payee"] == data["rows"][1]["local_payee"]
    assert path.read_bytes() == payload


@pytest.mark.parametrize("damage", ["missing", "mixed", "extra", "omitted"])
def test_no_automatic_reassignment_without_scoped_split_evidence(damage):
    data = pair()
    a, b = data["rows"]
    select_payee(b, {"id": "p3", "name": "South Market"})
    lines = a["inherited_payees"]
    key = next(iter(lines))
    if damage == "omitted":
        del a["inherited_payees"]
    elif damage == "missing":
        del lines[key]
    elif damage == "extra":
        lines["other"] = lines[key]
    else:
        lines[key] = {"id": "custom", "name": "Deliberate choice"}
    result = inspect_pair(data)
    assert result["reason"] == "unverified_split_payees"
    assert result["proposal"] is None


@pytest.mark.parametrize(
    ("edit_a", "edit_b", "expected"),
    [
        (None, None, "p"),
        (None, ("r", "Harbor", True), "r"),
        (("p", "Harbor", True), None, None),
        (None, ("p", "Corner", True), None),
        (("r", "Harbor", True), ("r", "Harbor", False), None),
        (("r", "Harbor", True), ("s", "Harbor", True), None),
    ],
)
def test_crossed_identity_and_choice_controls(edit_a, edit_b, expected):
    """Independently specified decisions. Neither procedure receives the answer."""
    data = pair()
    for row, origin, key, change in zip(
        data["rows"], data["origins"], ("p", "q"), (edit_a, edit_b), strict=True
    ):
        start = {"id": key, "name": "Corner"}
        origin["initial_payee"] = start
        row["local_payee"] = start
        row["inherited_payees"] = {c["id"]: start for c in row["splits"]}
        if change:
            row["local_payee"] = {"id": change[0], "name": change[1]}
            if change[2]:
                row["payee_choice"] = row["local_payee"].copy()
    data["rows"][1]["notes"] = "Dinner"
    plan = inspect_pair(data)
    if expected is None:
        assert plan["decision"] == "hold" and plan["proposal"] is None
        return
    assert plan["decision"] == "repair"
    result = plan["proposal"]
    assert result["payee"] == {"id": expected, "name": "Corner" if expected == "p" else "Harbor"}
    assert result["split_payees"] == {c["id"]: expected for c in data["rows"][0]["splits"]}
    assert result["amount"] == -3000 and result["notes"] == "Dinner"
    assert result["splits"] == data["rows"][0]["splits"]
