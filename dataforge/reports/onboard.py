"""Propose a report contract using separate owner-supplied historical transitions."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from .contract import Cell, Contract, Hold, Name, Record, Rule, _checked, reconcile
from .receiver import Key, parse
from .stage import digest


class Example(Record):
    """One historical transition, with the same basis as the target edition."""

    edition: str = Field(min_length=1, max_length=128)
    basis: str = Field(min_length=1, max_length=128)
    issued: str
    facts: str
    revised: str


class Shape(Record):
    """Candidate arithmetic without the target or source identity."""

    op: Literal["adjust", "replace", "mean", "sum", "count"]
    width: int = Field(default=1, ge=1, le=366)
    step: int = Field(default=1, ge=1, le=366)
    denominator: int = Field(default=1, ge=1, le=10**9)
    numerator: int = Field(default=1, ge=1, le=10**9)
    unit: int = Field(default=1, ge=1, le=10**9)
    rounding: Literal["exact", "even"] = "exact"


class History(Record):
    """The owner supplies method provenance, allowed operators and the change ceiling."""

    feed: Name
    issuer: Name
    basis: str = Field(min_length=1, max_length=128)
    edition: str = Field(min_length=1, max_length=128)
    max_edits: int = Field(ge=0, le=10000)
    shapes: tuple[Shape, ...] = Field(min_length=1, max_length=24)
    examples: tuple[Example, ...] = Field(min_length=2, max_length=24)


def _predict(rule: Rule, cell: Cell, facts: dict[Key, int]) -> int | None:
    test = cell.model_copy(update={"rule": rule})
    try:
        inputs = [facts[k] for k in test.dependencies()]
    except (KeyError, OverflowError):
        return None
    if rule.op != "adjust" and min(inputs) < 0:
        return None
    if rule.rounding == "exact":
        total = len(inputs) if rule.op == "count" else sum(inputs)
        scale = rule.denominator * (rule.width if rule.op == "mean" else 1)
        if total * rule.numerator % scale:
            return None
    return _checked(test, inputs)


def propose(history: History, issued: bytes, source: bytes) -> dict[str, object]:
    """Reject ambiguous histories and never read a current expected answer."""
    current = parse(issued)
    facts = parse(source, signed=True)
    targets = {s for s, _ in current}
    origins = {s for s, _ in facts}
    if len({e.edition for e in history.examples} | {history.edition}) != len(history.examples) + 1:
        raise Hold("Repeated or target edition in history")
    cases: dict[str, list[tuple[Cell, dict[Key, int], int]]] = {name: [] for name in targets}
    samples = set()
    for example in history.examples:
        if example.basis != history.basis:
            raise Hold("Method changed across examples")
        old = parse(example.issued.encode())
        new = parse(example.revised.encode())
        past = parse(example.facts.encode(), signed=True)
        if (
            old.keys() != new.keys()
            or {s for s, _ in old} != targets
            or {s for s, _ in past} != origins
        ):
            raise Hold("Population or source identity changed")
        fingerprint = (frozenset(old.items()), frozenset(past.items()))
        if fingerprint in samples or (old == current and past == facts):
            raise Hold("Repeated inputs or target leakage")
        samples.add(fingerprint)
        for (series, day), v in old.items():
            cases[series].append(
                (
                    Cell(series=series, period=date.fromisoformat(day), issued=v),
                    past,
                    new[series, day],
                )
            )
    if len(origins) * len(history.shapes) * sum(map(len, cases.values())) > 4096:
        raise Hold("Narrow the historical search")
    rules = sorted(
        {Rule(source=s, **shape.model_dump()) for s in origins for shape in history.shapes},
        key=lambda r: r.model_dump_json(),
    )
    explanation: dict[str, object] = {}
    mapped: dict[str, Rule | None] = {}
    for name in sorted(targets):
        rows = cases[name]
        options = [rule for rule in rules if all(_predict(rule, c, d) == v for c, d, v in rows)]
        if all(c.issued == v for c, _, v in rows):
            explanation[name] = {"state": "protect_for_review", "examples": len(rows)}
            mapped[name] = None
        elif len(options) == 1:
            mapped[name] = options[0]
            explanation[name] = {
                "state": "candidate",
                "examples": len(rows),
                "rule": options[0].model_dump(),
            }
        else:
            explanation[name] = {
                "state": "ambiguous" if options else "unsupported",
                "competing_rules": [o.model_dump() for o in options],
            }
    result: dict[str, object] = {
        "requires_confirmation": True,
        "series": explanation,
        "history": digest(history.model_dump_json().encode()),
        "draft": None,
    }
    if len(mapped) != len(targets):
        return result

    def make(roster: dict[Key, int], edition: str) -> Contract:
        return Contract(
            version=1,
            issuer=history.issuer,
            feed=history.feed,
            basis=history.basis,
            edition=edition,
            max_edits=history.max_edits,
            roster=tuple(
                Cell(series=s, period=date.fromisoformat(p), issued=v, rule=mapped[s])
                for (s, p), v in roster.items()
            ),
        )

    for sample in history.examples:
        replay = make(parse(sample.issued.encode()), sample.edition)
        computed = reconcile(replay, sample.issued.encode(), sample.facts.encode())
        if computed.values != parse(sample.revised.encode()):
            raise Hold("Complete historical replay disagrees")
    draft = make(current, history.edition)
    reconcile(draft, issued, source)
    result["draft"] = draft.model_dump(mode="json")
    return result
