"""The source record is private to the import track, never to the grader alone."""

import json

import pytest
from typer.testing import CliRunner

from dataforge.cli import app
from dataforge.duplicate_import import decide, parse
from scripts.ci.actual.corpus import cases, sample


def test_duplicate_import_cli(tmp_path):
    path = tmp_path / "pair.json"
    path.write_text(json.dumps(sample("split-note", True)))
    result = CliRunner().invoke(app, ["inspect-duplicate-import", str(path)])
    assert result.exit_code == 0, result.output
    answer = json.loads(result.output)
    assert answer["decision"] == "repair"
    assert answer["proposal"]["notes"] == "Weekend shop"
    assert answer["proposal"]["keep"] == "a"
    path.write_text('{"version":"1","version":"2"}')
    assert CliRunner().invoke(app, ["inspect-duplicate-import", str(path)]).exit_code == 1


def inspect(data):
    return decide(parse(json.dumps(data).encode()))


@pytest.mark.parametrize("name,old,new,note", cases())
def test_registered(name, old, new, note):
    for extra, expected in [(False, old), (True, new)]:
        result = inspect(sample(name, extra))
        assert result["decision"] == expected
        if expected == "repair":
            assert result["proposal"]["notes"] == note
        else:
            assert result["proposal"] is None


def test_same_history_admits_opposite_outcomes():
    copy = sample("manual-copy", False)
    assert copy == sample("untouched", False)
    assert {w["purchases"] for w in inspect(copy)["witnesses"]} == {1, 2}
    case = sample("two-notes", True)
    assert len(inspect(case)["witnesses"]) == 2
    case["rows"].reverse()
    assert inspect(case)["decision"] == "hold"


def test_altered_source_and_duplicate_child():
    data = sample("split-note", True)
    data["origins"][0]["source"]["amount"] -= 1
    assert inspect(data)["decision"] == "hold"
    data = sample("split-note", True)
    data["rows"][0]["splits"][1]["id"] = "a"
    assert inspect(data)["decision"] == "hold"


def test_packaged_readback_rejects_substitution_and_preserves_losses():
    from scripts.ci.actual.publish import grade, read_bundle

    evidence = read_bundle()
    for name, entry in evidence.items():
        assert grade(name, entry["trace"]) == entry
    assert evidence["first"]["grade"]["native_patch"] == {
        "balance": 7000,
        "split": True,
        "note": False,
        "parents": 1,
    }
    assert evidence["last"]["grade"]["native_patch"] == {
        "balance": 7000,
        "split": False,
        "note": True,
        "parents": 1,
    }
    trace = evidence["base"]["trace"]
    control = next(e for e in trace["events"] if e["name"] == "intentional copy")
    original, copy = control["original"], control["copy"]
    assert original["id"] != copy["id"]
    assert original["imported_id"] == copy["imported_id"] == "memo-2"
    assert original["raw_synced_data"] == copy["raw_synced_data"] and copy["raw_synced_data"]
    assert original["cleared"] is True and copy["cleared"] is False
    assert evidence["december"]["trace"]["storage"] == "opfs"
    memo = evidence["base"]["grade"]["memo"][0]
    assert memo["sameRow"] and memo["cleared"] is None
    assert memo["initial"] == memo["replayed"] == memo["peer"] == "Provider memo"
    trace["events"][-2] = evidence["november"]["trace"]["events"][-2]
    with pytest.raises(ValueError, match="mixed evidence"):
        grade("base", trace)


def test_examples_match_the_engine():
    from scripts.ci.actual.examples import examples
    from scripts.ci.actual.publish import ROOT, WEB

    inputs, outputs = examples()
    assert inputs == json.loads(
        (ROOT / "playground/api/samples/duplicate_import.json").read_bytes()
    )
    raw = (WEB / "examples.js").read_text(encoding="utf-8")
    assert outputs == json.loads(raw.strip().removeprefix("const examples = ").removesuffix(";"))
    expected = {
        "split": "repair",
        "conflict": "hold",
        "copy": "hold",
        "missing": "hold",
        "payee": "repair",
        "payee_unconfirmed": "hold",
        "payee_line": "hold",
        "payee_conflict": "hold",
        "payee_rename": "hold",
    }
    assert set(outputs) == set(expected)
    for scenario, variants in outputs.items():
        assert set(variants) == {"first", "last"}
        assert {v["result"]["decision"] for v in variants.values()} == {expected[scenario]}


@pytest.mark.parametrize("order", ["first", "last"])
def test_payee_replay_projection_and_cli(order, tmp_path):
    from scripts.ci.actual.examples import examples

    inputs, outputs = examples()
    s = inputs["payee"][order]
    annotated = next(row for row in s["rows"] if row["notes"])
    assert annotated["source"]["payee"] == "Corner Store"
    assert annotated["local_payee"]["name"] == "Orchard Market"
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps(s))
    run = CliRunner().invoke(app, ["inspect-duplicate-import", str(snapshot)])
    assert run.exit_code == 0, run.output
    result = json.loads(run.output)
    assert result == outputs["payee"][order]["result"]
    assert result["version"] == "actual_decision_v2"
    proposal = result["proposal"]
    assert proposal["drop"] == annotated["id"]
    assert proposal["payee"] == annotated["local_payee"]
    assert proposal["notes"] == "Weekend shop"
    assert [item["amount"] for item in proposal["splits"]] == [-2000, -1000]
    choice = annotated.pop("payee_choice")
    assert choice == annotated["local_payee"]
    assert s == inputs["payee_unconfirmed"][order]
    assert outputs["payee_unconfirmed"][order]["result"]["reason"] == "unconfirmed_payee_choice"
    snapshot.write_text(json.dumps(s))
    held = CliRunner().invoke(app, ["inspect-duplicate-import", str(snapshot)])
    assert held.exit_code == 1
    assert json.loads(held.output) == outputs["payee_unconfirmed"][order]["result"]
    for case in ("payee_conflict", "payee_rename", "payee_unconfirmed", "payee_line"):
        assert outputs[case][order]["result"]["proposal"] is None

    # The legacy contract projects all five distinct payee histories to the same case.
    for case in ("payee", "payee_conflict", "payee_rename", "payee_unconfirmed", "payee_line"):
        projected = inputs[case][order]
        projected["version"] = "actual_pair_v1"
        for row in projected["rows"]:
            del row["local_payee"]
            row.pop("inherited_payees", None)
            row.pop("payee_choice", None)
        for origin in projected["origins"]:
            del origin["initial_payee"]
        assert projected == inputs["split"][order]
