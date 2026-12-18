"""Discovery of correction boundaries and prospective value of one observation."""

from fractions import Fraction

import pytest

from dataforge.reports.evidence import Adjustment, RoundedWindow, assess
from dataforge.reports.forecast import Forecast, Scenario, compare, stability


def test_discover():
    w = RoundedWindow(mean=377576556, months=6, divisor=2400, unit=1000)
    cases = tuple(
        Scenario(name=name, changes=(Adjustment(id=name, delta=delta),))
        for name, delta in [
            ("first", -936),
            ("singleton", -937),
            ("near", -938),
            ("middle", -939),
            ("far", -940),
        ]
    )
    result = compare(Forecast(window=w, scenarios=cases))
    assert result["unchanged_delta_inclusive"] == [-936, 13464]
    assert result["already_resolved"] == {"first": 157324000}
    assert not result["options"][0]["meets_floor"]
    assert result["suggested_threshold"] == 2265459335
    assert not result["retention_authorized"]
    for option in result["options"]:
        for answer, names in [(True, "if_at_most"), (False, "if_above")]:
            for case in cases[1:]:
                actual = assess(w, case.changes, evidence=(option["threshold"], answer))
                assert (len(actual.values) == 1) == (case.name in option[names])
    assert compare(Forecast(window=w, scenarios=cases[:2]))["suggested_threshold"] is None


@pytest.mark.parametrize(
    "mean,width,divisor", [(0, 1, 1), (0, 6, 2), (7, 6, 3), (8, 5, 1), (13, 2, 4), (100, 12, 5)]
)
def test_first_transition(mean, width, divisor):
    w = RoundedWindow(mean=mean, months=width, divisor=divisor, unit=1)
    lo, hi, a, b = stability(w)
    possible = [i for i in range((mean + 1) * width + 1) if round(Fraction(i, width)) == mean]
    assert possible == list(range(lo, hi + 1))

    def unchanged(delta):
        return all(
            i + delta >= 0
            and round(Fraction(round(Fraction(i + delta, width)), divisor))
            == round(Fraction(mean, divisor))
            for i in possible
        )

    assert not unchanged(a - 1) and not unchanged(b + 1)
    assert all(unchanged(delta) for delta in range(a, b + 1))
