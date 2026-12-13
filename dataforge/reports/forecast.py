"""Prospective repair analysis using only an existing rounded release."""

from __future__ import annotations

from fractions import Fraction

from pydantic import Field, model_validator

from .contract import Hold, Name, Record
from .evidence import Adjustment, RoundedWindow, _rounded, _unique, _z3, assess


def _interval(value: int, scale: int) -> tuple[int, int]:
    """Integer preimage of nearest-even under division by a positive scale."""
    return (
        ((2 * value - 1) * scale + 1 + value % 2) // 2,
        ((2 * value + 1) * scale - value % 2) // 2,
    )


def stability(w: RoundedWindow) -> tuple[int, int, int, int]:
    """Return compatible totals and the full interval of universally invisible shifts."""
    lo, hi = _interval(w.mean, w.months)
    lo = max(0, lo)
    index = round(Fraction(w.mean, w.divisor))
    lower, upper = _interval(index, w.divisor)
    bottom = max(0, _interval(lower, w.months)[0])
    top = _interval(upper, w.months)[1]
    smallest, largest = bottom - lo, top - hi
    z = _z3()
    s, delta = z.Ints("released adjustment")
    solver = z.Solver()
    solver.set(timeout=1500)
    compatible = z.And(s >= 0, _rounded(solver, z, s, w.months, "original") == w.mean)
    updated = _rounded(solver, z, s + delta, w.months, "adjusted")
    shown = _rounded(solver, z, updated, w.divisor, "displayed")
    valid = z.And(s + delta >= 0, shown == index)
    _unique(
        solver,
        z,
        z.And(
            compatible == z.And(s >= lo, s <= hi),
            z.Implies(z.And(compatible, delta >= smallest, delta <= largest), valid),
            z.Implies(z.And(s == lo, delta == smallest - 1), z.Not(valid)),
            z.Implies(z.And(s == hi, delta == largest + 1), z.Not(valid)),
        ),
    )
    return lo, hi, smallest, largest


class Scenario(Record):
    name: Name
    changes: tuple[Adjustment, ...] = Field(min_length=1, max_length=256)
    priority: int = Field(default=1, ge=1, le=10000)


class Forecast(Record):
    window: RoundedWindow
    scenarios: tuple[Scenario, ...] = Field(min_length=1, max_length=32)
    min_histories: int = Field(default=2, ge=1, le=367)

    @model_validator(mode="after")
    def unique(self) -> Forecast:
        if len({s.name for s in self.scenarios}) != len(self.scenarios):
            raise ValueError("Duplicate scenario")
        return self


def compare(plan: Forecast) -> dict[str, object]:
    """Rank individual scenario questions by guaranteed priority resolved in the worst branch.

    These are advisory comparisons. There is no implicit probability of histories,
    no source read, and no authority to save even the highest ranked answer.
    """
    lo, hi, down, up = stability(plan.window)
    known = {}
    cuts: dict[str, int] = {}
    weights = {}
    for s in plan.scenarios:
        outcome = assess(plan.window, s.changes)
        if len(outcome.values) == 1:
            known[s.name] = outcome.values[0]
        elif outcome.threshold is not None:
            cuts[s.name] = outcome.threshold
            weights[s.name] = s.priority
        else:
            raise Hold("Unsupported result partition")
    options = []
    best = (0, 0)
    preferred = None
    for cut in sorted(set(cuts.values())):
        sizes = (cut - lo + 1, hi - cut)
        left = sorted(name for name, t in cuts.items() if t >= cut)
        right = sorted(name for name, t in cuts.items() if t <= cut)
        guaranteed = min(sum(weights[k] for k in branch) for branch in (left, right))
        admissible = min(sizes) >= plan.min_histories
        if admissible and (guaranteed, min(sizes)) > best:
            best = (guaranteed, min(sizes))
            preferred = cut
        options.append(
            {
                "threshold": cut,
                "class_sizes": sizes,
                "meets_floor": admissible,
                "if_at_most": left,
                "if_above": right,
                "guaranteed_priority": guaranteed,
            }
        )
    return {
        "unchanged_delta_inclusive": [down, up],
        "possible_sums": hi - lo + 1,
        "already_resolved": known,
        "ambiguous": cuts,
        "options": options,
        "suggested_threshold": preferred,
        "retention_authorized": False,
    }
