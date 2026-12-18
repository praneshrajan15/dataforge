"""Independent business specification and exact finite-domain verification."""

from collections.abc import Callable
from dataclasses import dataclass
from itertools import product

from discovery import Event, Expr, Mapping, Point, value
from rules import Block

DOMAIN = (range(201), range(4), (False, True))


@dataclass(frozen=True)
class Decision:
    binding: Mapping
    current: Point
    predecessor: str
    expression: Expr
    coverage: int


def oracle(binding: Mapping, raw: int, extra: int, included: bool,
           reserve: int = 0) -> tuple[Point, int]:
    """Define the contractual amount independently of any proposed expression."""
    if binding.field not in {"p", "q"} or (binding.offset is not None and
            (binding.field != "q" or binding.offset != "p")):
        raise Block("source mapping")
    amount = raw + extra + (0 if included else 5)
    # Two possible incoming fields. The alternate includes a standing five.
    if binding.field == "p":
        return Point(raw, (raw + 27) % 201, extra, 5, int(included)), amount
    if binding.offset:
        return Point(reserve, raw + 5 + reserve, extra, 5, int(included)), amount
    return Point((raw + 31) % 201, raw + 5, extra, 5, int(included)), amount


def probes(binding: Mapping) -> list:
    """Limited policy examples available to both sides, independent of case truth."""
    return [oracle(binding, n, b, i, offset) for n, b, i, offset in
            [(31, 0, True, 0), (36, 1, False, 1), (38, 3, True, 2), (40, 2, False, 3)]]


def challenge(binding: Mapping, evaluator: Callable[[Point], int]) -> int:
    """Return complete coverage or a witness against a proposed implementation."""
    count = 0
    reserves = range(4) if binding.offset else (0,)
    for n, b, included, reserve in product(*DOMAIN, reserves):
        point, expected = oracle(binding, n, b, included, reserve)
        actual = evaluator(point)
        if expected != actual:
            raise Block(f"counterexample {n},{b},{included}: {actual} vs {expected}")
        count += 1
    if count != 1608 * len(reserves):
        raise Block("incomplete proof")
    return count


def prove(binding: Mapping, facts: tuple[Event, ...], current: Point, before: str,
          proposal: Expr, domain: tuple = DOMAIN) -> Decision:
    """Rebuild assumptions and verify exact term references on all permitted inputs."""
    if domain != DOMAIN or not before or not proposal or not binding.version or not binding.event:
        raise Block("premise")
    relevant = [r for r in facts if (r.source, r.key, r.version, r.event) ==
                (binding.source, binding.key, binding.version, binding.event)]
    if not relevant or any(type(r.included) is not bool or
                           int(r.included) != current.included for r in relevant):
        raise Block("event evidence")
    fields = {t.lstrip("-") for t in proposal}
    if (len(proposal) > 4 or proposal[0] != binding.field
            or fields - {binding.field, binding.offset, "a", "b", "open", "covered"}):
        raise Block("unapproved dependency")
    if (any(type(x) is not int for x in vars(current).values()) or current.a != 5
            or current.b not in range(4) or current.included not in (0, 1)):
        raise Block("unsupported inputs")
    source = current.p if binding.field == "p" else current.q - 5
    if binding.offset:
        if current.p not in range(4):
            raise Block("offset bound")
        source -= current.p
    if source not in range(201):
        raise Block("source bound")
    count = challenge(binding, lambda row: value(proposal, row))
    return Decision(binding, current, before, proposal, count)
