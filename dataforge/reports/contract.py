"""An exact report language. JSON is untrusted until separately authorized."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .receiver import Key, parse

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Quantity = Annotated[int, Field(ge=0, lt=10**18)]


class Hold(ValueError):  # noqa: N818
    """No permitted complete decision could be established."""


class Record(BaseModel):
    """Closed, noncoercing report contract."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Rule(Record):
    """The window ends on the target date. Its stride is in whole days."""

    source: Name
    op: Literal["replace", "adjust", "sum", "count", "mean"]
    width: int = Field(default=1, ge=1, le=366)
    step: int = Field(default=1, ge=1, le=366)
    numerator: int = Field(default=1, gt=0, le=10**9)
    denominator: int = Field(default=1, gt=0, le=10**9)
    unit: int = Field(default=1, gt=0, le=10**9)
    rounding: Literal["even", "exact"] = "even"

    @model_validator(mode="after")
    def single(self) -> Rule:
        """An authoritative replacement names one item."""
        if self.op == "replace" and self.width != 1:
            raise ValueError("Ambiguous replacement")
        return self


class Cell(Record):
    """A roster cell with its issued value and optional revision rule."""

    series: Name
    period: date
    issued: Quantity
    rule: Rule | None = None

    @property
    def key(self) -> Key:
        return self.series, self.period.isoformat()

    def dependencies(self) -> list[Key]:
        """Enumerate expected inputs before reading what is available."""
        r = self.rule
        if r is None:
            return []
        return [
            (r.source, (self.period - timedelta(days=r.step * i)).isoformat())
            for i in range(r.width)
        ]


class Contract(Record):
    """The authorized edition and the full protected population."""

    version: Literal[1]
    feed: Name
    issuer: Name
    basis: str = Field(min_length=1, max_length=128)
    edition: str = Field(min_length=1, max_length=128)
    roster: tuple[Cell, ...] = Field(min_length=1, max_length=10000)
    max_edits: int = Field(ge=0, le=10000)

    @model_validator(mode="after")
    def unique(self) -> Contract:
        """Validate identity and bound calculation work."""
        if len({c.key for c in self.roster}) != len(self.roster):
            raise ValueError("Duplicate target")
        if sum(c.rule.width for c in self.roster if c.rule) > 100000:
            raise ValueError("Too many window terms")
        return self


@dataclass(frozen=True)
class Decision:
    """Complete expected recipient and minimal authorized differences."""

    values: dict[Key, int]
    edits: dict[Key, tuple[int, int]]
    dependencies: dict[Key, list[Key]]


def discover(report: bytes, source: bytes) -> dict[str, object]:
    """Suggest candidate relationships for a local owner to investigate."""
    issued = parse(report)
    observations = parse(source, signed=True)
    suggestions = {}
    for series in sorted({s for s, _ in issued}):
        dates = {p for s, p in issued if s == series}
        candidates = {s for s, p in observations if p in dates}
        suggestions[series] = sorted(candidates, key=lambda s: (s != series, s))
    return {
        "key": ["series", "period"],
        "measure": "value",
        "possible_sources": suggestions,
        "requires_confirmation": True,
        "issued_count": len(issued),
        "observation_count": len(observations),
    }


def _checked(cell: Cell, inputs: list[int]) -> int:
    from .evidence import prove

    rule = cell.rule
    if rule is None:
        return cell.issued
    if rule.op != "adjust" and min(inputs) < 0:
        raise Hold("Negative input outside signed adjustment")
    total = len(inputs) if rule.op == "count" else sum(inputs)
    divisor = rule.denominator * (rule.width if rule.op == "mean" else 1)
    x = Fraction(total * rule.numerator, divisor)
    if rule.rounding == "exact" and x.denominator != 1:
        raise Hold("Nonintegral result")
    output = round(x) * rule.unit + (cell.issued if rule.op == "adjust" else 0)
    if not 0 <= output < 10**18:
        raise Hold("Outside report range")
    prove(cell, inputs, output)
    return output


def reconcile(policy: Contract, report: bytes, source: bytes) -> Decision:
    """Compare a complete bound predecessor with an independent observation roster."""
    try:
        current = parse(report)
        facts = parse(source, signed=True)
        deps = {c.key: c.dependencies() for c in policy.roster}
    except (csv.Error, ValueError, OverflowError) as exc:
        raise Hold("Malformed input") from exc
    if current != {c.key: c.issued for c in policy.roster}:
        raise Hold("Issued population or values changed")
    if set(facts) != {key for keys in deps.values() for key in keys}:
        raise Hold("Source coverage differs from the approved scope")
    values = {c.key: _checked(c, [facts[k] for k in deps[c.key]]) for c in policy.roster}
    changes = {k: (v, values[k]) for k, v in current.items() if v != values[k]}
    if len(changes) > policy.max_edits:
        raise Hold("Change budget exceeded")
    return Decision(values, changes, deps)
