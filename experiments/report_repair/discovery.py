"""Deterministic search on observed expressions, without a write capability."""

from dataclasses import dataclass
from itertools import product
from time import monotonic

from rules import Block

# Terms describe constrained scalar operations. No arbitrary SQL or formula input.
Expr = tuple[str, ...]
Key = tuple[str, str]


@dataclass(frozen=True)
class Mapping:
    key: Key
    source: str
    field: str
    event: str
    version: str
    offset: str | None = None


@dataclass(frozen=True)
class Event:
    key: Key
    source: str
    event: str
    included: bool
    version: str


@dataclass(frozen=True)
class Point:
    p: int
    q: int
    b: int
    a: int
    included: int


def observation(binding: Mapping, records: tuple[Event, ...]) -> bool:
    """A coincident total or an unrelated notice cannot identify inclusion."""
    states = {r.included for r in records if r.key == binding.key
              and r.source == binding.source and r.version == binding.version
              and r.event == binding.event}
    if len(states) != 1 or type(next(iter(states))) is not bool:
        raise Block("conflicting event" if states else "missing event")
    return states.pop()


def value(expr: Expr, row: Point) -> int:
    """Evaluate the proposal at one observed point."""
    fields = {"p": row.p, "q": row.q, "a": row.a, "b": row.b,
              "open": 0 if row.included else row.a,
              "covered": row.a if row.included else 0}
    result = 0
    for term in expr:
        if term.removeprefix("-") not in fields:
            raise Block("unknown operation")
        result += (-1 if term.startswith("-") else 1) * fields[term.removeprefix("-")]
    return result


def search(old: Expr, binding: Mapping, probes: list[tuple[Point, int]],
           limit: int = 4096, seconds: float = 30) -> tuple[Expr, int]:
    """Enumerate short sums by edit distance using diagnostic observations only."""
    if binding.field not in ("p", "q") or not probes:
        raise Block("missing binding")
    deadline = monotonic() + seconds
    choices = ("a", "b", "open", "covered", "-a", "-b", "-open", "-covered")
    if binding.offset:
        choices += ("-" + binding.offset,)
    attempts = 0
    # Keep a working expression if it satisfies every independent probe.
    for size in range(4):
        pool = [(f, *terms) for f in ("p", "q") for terms in product(choices, repeat=size)]
        def distance(expr: Expr) -> tuple:
            return sum(a != b for a, b in zip(old, expr)), expr
        for candidate in sorted(pool, key=distance):
            attempts += 1
            if attempts > min(limit, 4096) or monotonic() >= deadline:
                raise Block("search exhausted")
            if candidate[0] == binding.field and all(value(candidate, x) == y for x, y in probes):
                return candidate, attempts
    raise Block("no supported expression")


def native(binding: Mapping) -> Expr:
    """Maintained projection from a net or already uplifted source."""
    if binding.field == "p":
        return ("p", "b", "open")
    if binding.field == "q":
        projection = ("q", "b", "-covered")
        return (*projection, "-" + binding.offset) if binding.offset else projection
    raise Block("unknown feed")
