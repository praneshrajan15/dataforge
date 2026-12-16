"""Small experimental policy language. Review has no publication capability."""

import itertools
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction

from dataforge.reports.onboard import History
from dataforge.reports.receiver import parse


class Block(ValueError):
    """The requested result lacks evidence or authority."""


@dataclass(frozen=True)
class Approval:
    actor: str
    version: str
    reports: tuple[str, ...]
    order: str
    start: int
    end: int
    expires: int


@dataclass(frozen=True)
class Window:
    report: str
    end: date
    version: str
    issued: int

    def resolve(self, grant: Approval | None, rows: list, clock: int) -> int:
        """Require independent authority and complete dated coverage."""
        if not grant or grant.actor != "owner" or self.report not in grant.reports or (
            self.end.year != 2026 or not grant.start <= self.end.month <= grant.end
            or self.version != grant.version or clock >= grant.expires
        ):
            raise Block("unconfirmed or outside approval")
        keys = [("sa", self.end - timedelta(weeks=w)) for w in (3, 2, 1, 0)]
        facts = {(s, d): v for s, d, v in rows}
        if set(facts) != set(keys) or len(rows) != len(keys):
            raise Block("coverage")
        terms = tuple(facts[k] for k in keys)
        if self.issued not in (1000, 1001) or any(type(t) is not int or abs(t) > 4 for t in terms):
            raise Block("domain")
        return weekly(self.issued, terms, grant.order)


def weekly(base: int, terms: tuple, order: str) -> int:
    """Independent integer specification with ties to even."""
    if len(terms) != 4 or order not in ("total", "adjust"):
        raise Block("unsupported")
    n = sum(terms) + (4 * base if order == "total" else 0)
    q, r = divmod(abs(n), 4)
    rounded = (q + int(r > 2 or (r == 2 and q % 2))) * (-1 if n < 0 else 1)
    return rounded + (base if order == "adjust" else 0)


def calculate(base: int, terms: tuple, policy: str) -> int | None:
    """Execute one proposed calculation, including adverse variants."""
    x = Fraction(sum(terms), 4)
    if policy == "exact":
        return None if x.denominator != 1 else base + int(x)
    if policy == "short":
        return round(base + Fraction(terms[2] + terms[3] - terms[1], 4))
    if policy == "truncate":
        return base + int(x)
    if policy not in {"total", "adjust", "away", "away_total"}:
        raise Block("unsupported")
    offset = base if policy in {"adjust", "away"} else 0
    x += base - offset
    if policy.startswith("away"):
        return offset + (1 if x >= 0 else -1) * int(abs(x) + Fraction(1, 2))
    return offset + round(x)


def review(history: History) -> dict:
    """Show the consequences of options consistent with the saved weekly figures."""
    policies = ["exact", "adjust", "total", "away", "away_total", "truncate", "short"]
    for sample in history.examples:
        old, new = parse(sample.issued.encode()), parse(sample.revised.encode())
        facts = parse(sample.facts.encode(), signed=True)
        key, = (k for k in old if k[0] == "mean4")
        end = date.fromisoformat(key[1])
        keys = [("sa", (end - timedelta(weeks=w)).isoformat()) for w in (3, 2, 1, 0)]
        if set(facts) != set(keys) | {("nsa", key[1])} or old.keys() != new.keys():
            raise Block("incomplete history")
        terms = tuple(facts[k] for k in keys)
        policies = [p for p in policies if calculate(old[key], terms, p) == new[key]]
    if "short" not in policies:
        raise Block("fault did not fit historical records")
    policies.remove("short")  # inadmissible dependency set
    probes = [(1000, (4, 2, 2, 2)), (1001, (4, 2, 2, 2)), (1000, (-4, -4, -4, -2))]
    return {p: tuple(calculate(b, v, p) for b, v in probes) for p in policies}


def check(order: str, proposal: str, domain: list) -> int:
    """Check ordered vectors, retaining counterexamples even when totals coincide."""
    if len(domain) != 6561 or set(domain) != set(itertools.product(range(-4, 5), repeat=4)):
        raise Block("invalid domain")
    count = 0
    for base, terms in itertools.product((1000, 1001), domain):
        actual = calculate(base, terms, proposal)
        expected = weekly(base, terms, order)
        if actual != expected:
            raise Block(f"counterexample {base} {terms}: {actual} expected {expected}")
        count += 1
    return count
