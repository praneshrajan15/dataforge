"""Historical training examples are synthetic and separate from the test edition."""

import json
from pathlib import Path

import pytest

from dataforge.reports.contract import Contract, Hold, reconcile
from dataforge.reports.onboard import History, Shape, propose
from tests.reports.reference import expected

CASE = Path(__file__).parent / "cases" / "weekly"
H = History.model_validate_json((CASE / "history.json").read_bytes())
ISSUED = (CASE / "issued.csv").read_bytes()
SOURCE = (CASE / "source.csv").read_bytes()


def test_separate_examples_discover_current_dependencies():
    result = propose(H, ISSUED, SOURCE)
    assert result["requires_confirmation"]
    assert result["series"]["sa"]["rule"]["op"] == "adjust"
    assert result["series"]["mean4"]["rule"]["width"] == 4
    assert result["series"]["nsa"]["rule"]["op"] == "replace"
    draft = Contract.model_validate_json(json.dumps(result["draft"]))
    assert reconcile(draft, ISSUED, SOURCE).values == expected(CASE, "revised")


def test_ambiguous_and_counterexample():
    tie = Shape(op="adjust", width=4, step=7, denominator=4, rounding="even")
    ambiguous = H.model_copy(update={"shapes": (*H.shapes, tie)})
    result = propose(ambiguous, ISSUED, SOURCE)
    assert result["series"]["mean4"]["state"] == "ambiguous"
    assert result["draft"] is None
    first, last = H.examples
    bad = first.model_copy(update={"revised": first.revised.replace("1100", "1101")})
    assert propose(H.model_copy(update={"examples": (bad, last)}), ISSUED, SOURCE)["draft"] is None
    with pytest.raises(Hold, match="Method"):
        propose(
            H.model_copy(update={"examples": (first, last.model_copy(update={"basis": "other"}))}),
            ISSUED,
            SOURCE,
        )
    with pytest.raises(Hold, match="target leakage"):
        propose(H, first.issued.encode(), first.facts.encode())
