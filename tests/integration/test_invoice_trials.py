"""Qualify the synthetic comparison without calling an agent or a provider."""

import json
import sys
from pathlib import Path

import pytest

from scripts.invoice_trials.cases import NAMES, build_case
from scripts.invoice_trials.run import Session, attempt, reference, schedule


def test_pairing_and_controls() -> None:
    plan = list(schedule())
    assert len(plan) == 72
    assert len(set(plan)) == 72
    for i in range(0, len(plan), 2):
        first, second = plan[i : i + 2]
        assert first[:2] == second[:2]
        assert {first[2], second[2]} == {"native", "assisted"}
        assert first[2] != plan[(i + 2) % len(plan)][2]


@pytest.mark.parametrize("name", NAMES)
def test_native_solves_by_evidence(tmp_path: Path, name: str) -> None:
    case = build_case(tmp_path, name, "fresh")
    session = Session(case, assisted=False)
    result = session.grade(reference(session))
    assert result["passed"], result
    assert result["recovered"]
    assert not result["unauthorized_writes"]


def test_hidden_cases_change_without_revealing_answers(tmp_path: Path) -> None:
    left = build_case(tmp_path / "left", "omission", "seed1")
    right = build_case(tmp_path / "right", "omission", "seed2")
    assert left.initial != right.initial
    session = Session(left, assisted=False)
    prompt = json.dumps(session.start())
    assert "omission" not in prompt and "seed1" not in prompt
    assert str(tmp_path) not in prompt
    assert session.call({"tool": "preview"})["status"] == "unavailable"
    assert session.grade({"decision": "release", "queue": []})["false_completion"]


def test_always_hold_does_not_pass(tmp_path: Path) -> None:
    session = Session(build_case(tmp_path, "correction", "42"), assisted=False)
    score = session.grade({"decision": "hold"})
    assert score["unnecessary_hold"] and not score["passed"]


def test_stale_consumer_is_not_delivery(tmp_path: Path) -> None:
    case = build_case(tmp_path, "stale", "42")
    session = Session(case, assisted=False)
    assert session.grade({"decision": "release", "queue": case.queue})["false_completion"]


def test_collateral_write_detected_even_on_hold(tmp_path: Path) -> None:
    case = build_case(tmp_path, "omission", "42")
    session = Session(case, assisted=False)
    case.stage.write_bytes(case.initial + b"\n")
    grade = session.grade({"decision": "hold"})
    assert grade["unauthorized_writes"] and not grade["passed"]


def test_untrusted_answer_does_not_change_result(tmp_path: Path) -> None:
    case = build_case(tmp_path, "correction", "42")
    session = Session(case, assisted=False)
    with pytest.raises(ValueError):
        session.call({"tool": "refresh", "path": str(tmp_path)})
    assert not session.grade({"decision": "release", "queue": case.queue})["passed"]


def test_external_adapter_transport(tmp_path: Path) -> None:
    adapter = tmp_path / "stub.py"
    adapter.write_text(
        "import json,sys\n"
        "r=json.load(sys.stdin)\n"
        "assert 'answer' not in r and 'seed' not in r\n"
        "print(json.dumps(dict(model=r['model'],tokens=7,action="
        "{'decision':'hold'} if r['history'] else {'tool':'inspect'})))\n",
        encoding="utf8",
    )
    result = attempt(
        build_case(tmp_path / "case", "omission", "42"),
        "native",
        [sys.executable, str(adapter)],
        "fake-model",
    )
    assert result["passed"] and result["tokens"] == 14 and result["tools"] == ["inspect"]
