"""Integer evidence, checked using independently constrained rounded results."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from importlib import import_module
from typing import Any, Literal

from pydantic import Field

from .contract import Cell, Hold, Quantity, Record


def _z3() -> Any:
    try:
        return import_module("z3")
    except (ImportError, OSError) as exc:
        raise Hold("Independent verifier unavailable") from exc


def _rounded(solver: Any, z: Any, x: Any, d: int, label: str) -> Any:
    # Integer relation rather than a second implementation of Fraction.round.
    y = z.Int(label)
    error = z.Abs(2 * (x - d * y))
    solver.add(z.Or(error < d, z.And(error == d, y % 2 == 0)))
    return y


def _unique(solver: Any, z: Any, claim: Any) -> None:
    if solver.check() != z.sat:
        raise Hold("Calculation is not satisfiable or timed out")
    solver.add(z.Not(claim))
    if solver.check() != z.unsat:
        raise Hold("Independent verifier could not establish the result")


def prove(cell: Cell, inputs: list[int], value: int) -> None:
    """Reject a proposed value when a different constrained result is possible."""
    r = cell.rule
    if r is None or len(inputs) != r.width:
        raise Hold("Missing rule or incomplete window")
    z = _z3()
    solver = z.Solver()
    solver.set(timeout=1200)
    total = z.Sum([z.IntVal(1 if r.op == "count" else v) for v in inputs])
    divisor = r.denominator
    if r.op == "mean":
        divisor *= len(inputs)
    raw = total * r.numerator
    if r.rounding == "exact":
        solver.add(raw % divisor == 0)
    k = _rounded(solver, z, raw, divisor, "scaled")
    _unique(solver, z, k * r.unit + (cell.issued if r.op == "adjust" else 0) == value)


class RoundedWindow(Record):
    """A fixed complete window for which only a rounded mean survives."""

    mean: Quantity
    months: int = Field(ge=1, le=366)
    divisor: int = Field(gt=0, le=10**9)
    unit: int = Field(gt=0, le=10**9)


class Adjustment(Record):
    """An independently authorized, non-overlapping net change."""

    id: str = Field(min_length=1, max_length=128)
    delta: int = Field(gt=-(10**18), lt=10**18)


@dataclass(frozen=True)
class Outcomes:
    """Keep witnesses in the local reasoning process."""

    values: tuple[int, ...]
    threshold: int | None
    question: str | None


def assess(
    window: RoundedWindow,
    changes: Sequence[Adjustment],
    *,
    withdraw: set[str] | None = None,
    allow_question: bool = False,
    evidence: tuple[int, bool] | None = None,
) -> Outcomes:
    """Compute the exact display set, deduplicating corrections by intent."""
    terms: dict[str, int] = {}
    for event in changes:
        if terms.setdefault(event.id, event.delta) != event.delta:
            raise Hold("One correction ID has multiple meanings")
    removed = withdraw or set()
    if not removed <= terms.keys():
        raise Hold("Unknown withdrawal")
    delta = sum(amount for key, amount in terms.items() if key not in removed)
    n = window.months
    center = window.mean * n
    possible = {}
    for total in range(max(0, center - n), center + n + 1):
        if evidence is not None and (total <= evidence[0]) != evidence[1]:
            continue
        if round(Fraction(total, n)) != window.mean:
            continue
        if total + delta < 0:
            raise Hold("Change incompatible with a nonnegative history")
        d = round(Fraction(total + delta, n))
        possible[total] = round(Fraction(d, window.divisor)) * window.unit
    answers = tuple(sorted(set(possible.values())))
    if not answers:
        raise Hold("Observation contradicts the released mean")
    z = _z3()
    solver = z.Solver()
    solver.set(timeout=1500)
    s = z.Int("original_sum")
    solver.add(s >= 0, _rounded(solver, z, s, n, "mean") == window.mean)
    if evidence is not None:
        solver.add(s <= evidence[0] if evidence[1] else s > evidence[0])
    updated = _rounded(solver, z, s + delta, n, "updated")
    shown = _rounded(solver, z, updated, window.divisor, "shown") * window.unit
    for answer in answers:
        solver.push()
        solver.add(shown == answer)
        if solver.check() != z.sat:
            raise Hold("Unreachable or unverified answer")
        solver.pop()
    _unique(solver, z, z.And(s + delta >= 0, z.Or([shown == a for a in answers])))
    bound = None
    question = None
    if len(answers) == 2:
        bound = max(k for k, v in possible.items() if v == answers[0])
        if allow_question:
            question = f"Was the original sum at most {bound}?"
    return Outcomes(answers, bound, question)


def readiness(
    now: datetime, loss: Sequence[datetime | None], seconds: int
) -> Literal["available", "unknown", "at_risk"]:
    """The full action including verification and retry must fit before loss."""
    if (
        not loss
        or seconds <= 0
        or now.tzinfo is None
        or any(t is None or t.tzinfo is None for t in loss)
    ):
        return "unknown"
    return (
        "available"
        if now + timedelta(seconds=seconds) < min(t for t in loss if t is not None)
        else "at_risk"
    )
