"""Independent query policy for the offline dispatch trial.

The native forecast tests possibility. The policy estimates support conditional
on completing a path, then plans purchases under both service outcomes. None
of those estimates is evidence for the receiver.
"""

from collections import Counter
from copy import copy
from dataclasses import dataclass
from functools import cache
from math import sqrt

import competitor

Document = competitor.Document
Signals = dict[str, bool]
Episode = list[Document]


def _kind(s: Signals) -> tuple[bool, ...]:
    # For a nonempty optional value, even preservation needs a positive decision.
    return s["optional"], s["optional"] and s["existing"], s["blank"], s["lookup"], s["measured"]


def _rates(episodes: list[Episode], local: int, signals: Signals) -> tuple[float, float, float]:
    """Estimate support with a missing default, unknown default and visible default.

    Treat a completed group as correlated observations. Give it square-root
    weight and borrow most from similar chains within the same kind of notice.
    Pool practice as a weak prior so this business can reverse its predictions.
    Omitted groups contribute neither successes nor failures.
    """
    prior = observed = nearby = mass = 0.0
    semantic = {"primary", "register", "conditional", "multiple", "joint", "linked"}
    for i, episode in enumerate(episodes):
        for record in episode:
            other = record["signals"]
            if _kind(other) != _kind(signals) or not record["total"]:
                continue
            distance = sum(2 if k in semantic else 1 for k in signals if signals[k] != other[k])
            similarity = 0.5 ** (distance / 2)
            weight = sqrt(record["total"]) * similarity
            rate = record["verified"] / record["total"]
            if i < len(episodes) - local:
                prior += weight * rate
                mass += weight
            else:
                # Exact matches also supply a business-specific estimate.
                # Discount neighboring groups more sharply inside the business.
                weight *= similarity + float(distance == 0)
                observed += weight * rate
                nearby += weight
    shrink = max(1.0, mass / 3)
    positive = prior / shrink + 2 * observed
    total = mass / shrink + 2 * nearby

    # One, none, or conflicting applicable decisions: only one can rescue
    # a missing default. Once a primary changes what is known, downweight
    # the marginal rate from the initial observation.
    election = signals["optional"] and signals["existing"]
    ordinary = signals["blank"] or (signals["optional"] and not signals["existing"])
    rare = 1.0 if election else 0.125
    known = 1.0 if ordinary or not signals["primary"] else 0.125
    return (
        (1 + rare * positive) / (3 + rare * total),
        (1 + positive) / (2 + total),
        (3 + known * positive) / (4 + known * total),
    )


@dataclass(frozen=True)
class _Outcome:
    pages: int
    value: float
    probability: float


@dataclass(frozen=True)
class _Fork:
    reveal: int
    outcomes: tuple[_Outcome, ...]


def _forecast(
    case: competitor._Forecast,
    bits: dict[str, int],
    affordable: set[int],
    rates: tuple[float, float, float],
) -> _Fork | None:
    """Predict which purchases might settle a row and when to reconsider them."""
    fixed, pending = case._lookup("policy")
    if len(fixed) > 1 or any(case._stuck(scope) for scope, _ in pending):
        return None
    rules: list[tuple[tuple[str, list[str]], competitor._Inputs | None]]
    if fixed:
        rules = [(fixed[0], competitor._EMPTY)]
    else:
        rules = [(rule, case._inputs(scope, competitor._EMPTY)) for scope, rule in pending]
    if not rules or not case.primary <= bits.keys():
        return None

    def mask(pages: competitor.Bundle) -> int:
        return sum(bits[p] for p in pages)

    low, unknown, high = rates
    primary = mask(case.primary)
    outcomes = []
    # Without hypothetical future tables, is the default already usable?
    visible = copy(case)
    visible.primary = frozenset()
    probability = 1 / len(rules)
    for (clause, channels), inputs in rules:
        case.requires_override = True
        path = case._bundle(clause, channels, inputs) if inputs is not None else None
        if inputs is None or not path or not path <= bits.keys() or mask(path) not in affordable:
            outcomes.append(_Outcome(0, 0.0, probability))
            continue
        pages = mask(path)
        register = pages ^ primary
        if case.requires_override:
            value = low
            if primary and register and len(rules) == 1:
                # A negative register probe can save the entire primary cost.
                return _Fork(register, (_Outcome(pages, 1.0, low), _Outcome(0, 0.0, 1 - low)))
        elif visible._default_possible(clause, channels, inputs) or any(
            case._lookup(("decisions", c), inputs)[0] for c in channels
        ):
            value = high if register else 1.0
        else:
            value = unknown
            if primary and register and len(rules) == 1 and low < unknown < high:
                # The primary may establish a fallback or leave only a possible
                # exception. Preserve the marginal forecast across both branches.
                chance = (unknown - low) / (high - low)
                return _Fork(
                    primary, (_Outcome(pages, high, chance), _Outcome(pages, low, 1 - chance))
                )
        outcomes.append(_Outcome(pages, value, probability))
    if not any(o.pages for o in outcomes):
        return None
    # Equivalent notices have the same continuation. Combine their mass before
    # spending the search budget on combinations of different rows.
    distinct = tuple(
        _Outcome(o.pages, o.value, o.probability * n) for o, n in Counter(outcomes).items()
    )
    different = len(distinct) > 1 and any(o.pages & ~primary for o in distinct)
    return _Fork(primary if different else 0, distinct)


def _compress(groups: Counter[_Fork], count: int) -> tuple[list[float], list[_Fork]]:
    """Keep bounded joint revelations, retaining marginal utility everywhere."""
    fixed = [0.0] * count
    active: list[tuple[_Fork, int]] = []
    room = 128
    for fork, size in groups.most_common():
        if fork.reveal and len(fork.outcomes) <= room:
            active.append((fork, size))
            room //= len(fork.outcomes)
        else:
            for o in fork.outcomes:
                fixed[o.pages] += size * o.value * o.probability

    # Give identical rows independent revelations while space permits. On
    # overflow a block of rows shares a revelation, never a final verdict.
    while room > 1:
        candidates = [i for i, (f, n) in enumerate(active) if n > 1 and len(f.outcomes) <= room]
        if not candidates:
            break
        i = max(candidates, key=lambda j: active[j][1])
        fork, size = active[i]
        active[i] = fork, size // 2
        active.append((fork, size - size // 2))
        room //= len(fork.outcomes)
    branches = [
        _Fork(f.reveal, tuple(_Outcome(o.pages, o.value * n, o.probability) for o in f.outcomes))
        for f, n in active
    ]
    for bit in (1 << i for i in range(count.bit_length() - 1)):
        for mask in range(count):
            if mask & bit:
                fixed[mask] += fixed[mask ^ bit]
    return fixed, branches


def _purchase(
    fixed: list[float],
    forks: list[_Fork],
    affordable: set[int],
    prices: dict[int, int],
    unreliable: int,
    order: list[int],
) -> int:
    """Optimize failure yield, full yield, then mean charges and query count.

    One page may fail. A full reply can always mimic the failure continuation,
    so the objective first maximizes forecast support in the failure state.
    Conditional notices are unknown in both states. Average over the possible
    revelations and condition future purchases on the answer actually seen.
    """

    @cache
    def search(
        won: int, used: int, seen: tuple[int, ...]
    ) -> tuple[float, float, float, float, int]:
        score = fixed[won]
        for i, fork in enumerate(forks):
            if seen[i]:
                outcome = fork.outcomes[seen[i] - 1]
                if outcome.pages & won == outcome.pages:
                    score += outcome.value
            elif won & fork.reveal == fork.reveal:
                failed = delivered = cost = queries = 0.0
                for j, outcome in enumerate(fork.outcomes, 1):
                    state = seen[:i] + (j,) + seen[i + 1 :]
                    a, b, c, d, _ = search(won, used, state)
                    failed += outcome.probability * a
                    delivered += outcome.probability * b
                    cost += outcome.probability * c
                    queries += outcome.probability * d
                return failed, delivered, cost, queries, 0

        best = (score, score, 0.0, 0.0, 0)
        rank = (round(score, 9), round(score, 9), 0.0, 0.0)
        for bit in order:
            new = used | bit
            if used & bit or new not in affordable:
                continue
            failed, delivered, cost, queries, _ = search(won | bit, new, seen)
            if bit == unreliable:
                failed, _, wasted, attempts, _ = search(won, new, seen)
                cost = (cost + wasted) / 2
                queries = (queries + attempts) / 2
            cost -= prices[bit]
            queries -= 1
            key = (round(failed, 9), round(delivered, 9), round(cost, 9), round(queries, 9))
            if key > rank:
                best, rank = (failed, delivered, cost, queries, bit), key
        return best

    first = search(0, 0, (0,) * len(forks))[-1]
    search.cache_clear()
    return first


def choose(
    grant: Document,
    packet: Document,
    rows: list[competitor.Row],
    tried: dict[str, bool],
    history: list[Document],
    episodes: list[Episode],
    plan: Document,
    initial_signals: list[Signals],
) -> str | None:
    """Choose one authorized request from the current signed, partial capture."""
    slots = min(
        grant.get("queries", 0) - len(tried),
        grant["limit"] - len(packet["materials"]) - sum(not ok for ok in tried.values()),
    )
    if slots <= 0:
        return None
    db = competitor._Index(grant, packet, rows)
    catalog = db.catalog
    allowance = min(grant["budget"], grant["expires"] - grant["as_of"])
    budget = allowance - sum(catalog[k]["cost"] for k in tried)
    allowed = set(grant["available"]).difference(tried, db.available)
    pages = sorted(k for k in allowed if catalog[k]["cost"] <= budget)
    if not pages:
        return None
    if len(pages) > 6 or sum(not catalog[k]["firm"] for k in pages) > 1:
        return competitor.choose(grant, packet, rows, tried, history)
    bits = {page: 1 << i for i, page in enumerate(pages)}
    unreliable = sum(bit for p, bit in bits.items() if not catalog[p]["firm"])
    prices = {bit: catalog[p]["cost"] for p, bit in bits.items()}
    count = 1 << len(pages)
    affordable = {
        mask
        for mask in range(count)
        if mask.bit_count() <= slots and sum(v for b, v in prices.items() if b & mask) <= budget
    }

    profiles: dict[tuple[tuple[str, bool], ...], tuple[float, float, float]] = {}
    groups: Counter[_Fork] = Counter()
    first = {}
    for i, (row, decision, signals) in enumerate(
        zip(rows, plan["decisions"], initial_signals, strict=True)
    ):
        if decision["action"] != "hold":
            continue
        key = tuple(sorted(signals.items()))
        if key not in profiles:
            profiles[key] = _rates(episodes, grant["edition"] - 1, signals)
        route = _forecast(competitor._Forecast(db, row), bits, affordable, profiles[key])
        if route is not None:
            groups[route] += 1
            for bit in prices:
                if any(o.pages & bit for o in route.outcomes):
                    first.setdefault(bit, i)
    if not groups:
        return None

    # Only exact planning ties reach this order. Favor informative probes,
    # productive structural peers, then the earliest affected input row.
    priority = {}
    for page, bit in bits.items():
        if bit not in first:
            continue
        cost = prices[bit]
        reveal = sum(n for f, n in groups.items() if f.reveal & bit)
        size = sum(n for f, n in groups.items() if any(o.pages & bit for o in f.outcomes))
        primary = page in db.files
        _, yield_rate = competitor._estimate(history, primary, catalog[page]["firm"], cost, size)
        priority[bit] = (reveal / cost, size / cost, yield_rate, primary, -cost, -first[bit])
    order = sorted(priority, key=priority.__getitem__, reverse=True)
    fixed, forks = _compress(groups, count)
    selected = _purchase(fixed, forks, affordable, prices, unreliable, order)
    return pages[selected.bit_length() - 1] if selected else None
