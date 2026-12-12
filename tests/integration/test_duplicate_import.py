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
