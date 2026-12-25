"""Native adaptive acquisition for the bounded, offline dispatch trial.

Predict terminal support using only released practice and this worker's lagged
receipts. Resolve the actual joins again after each purchase. No estimate here
can supply a missing decision, grant permission or certify a value.
"""

from collections import Counter, defaultdict
from functools import cache
from math import comb

import competitor
import rival
import steward

from dataforge.evidence.forks import options

Document = competitor.Document
Comparison = dict[str, list[int]]
# A branch carries its probability and terminal utility for every delivered set.
Branch = tuple[float, tuple[float, ...]]


def _role(signal: rival.Signals) -> str:
    if signal["conditional"]:
        return "conditional"
    if signal["optional"] and signal["existing"]:
        return "election"
    if signal["blank"] or signal["optional"]:
        return "default"
    if signal["measured"]:
        return "measured"
    return "lookup" if signal["lookup"] else "other"


def _support(
    signal: rival.Signals,
    episodes: list[rival.Episode],
    recent: list[rival.Episode],
    extra: list[Comparison],
) -> float:
    """Give a completed export at most one vote, regardless of correlated rows."""
    role = _role(signal)
    # An optional value already in use needs a positive election. A visible
    # default ordinarily survives even an empty register.
    base = {"default": 0.9, "election": 1 / 3}.get(role, 2 / 3)

    def pool(history: list[rival.Episode], local: bool) -> tuple[float, float]:
        gain = mass = 0.0
        for age, episode in enumerate(reversed(history)):
            hits = weight = 0.0
            for group in episode:
                peer = group["signals"]
                if _role(peer) != role or not group["total"]:
                    continue
                distance = sum(peer[k] != v for k, v in signal.items())
                similarity = 0.5 ** (distance / 3)
                if peer["register"] != signal["register"] or peer["primary"] != signal["primary"]:
                    similarity *= 0.5
                weight += similarity
                hits += similarity * group["verified"] / group["total"]
            discount = (0.5 ** (age / 3) if local else 1.0) / max(1.0, weight)
            gain += hits * discount
            mass += weight * discount
        return gain, mass

    # Both practice sources are weak priors. Paired trials contribute gain
    # over stopping per exposed row, never the immediate yield of a prefix.
    correct, count = pool(episodes, False)
    trials = [e[role][0] / e[role][1] for e in extra if role in e and e[role][1]]
    prior = base + correct / max(2.0, count) + sum(trials) / max(2, len(trials))
    votes = 1 + min(1.0, count / 2) + min(1.0, len(trials) / 2)
    local, mass = pool(recent[-16:], True)
    return (prior / votes + local) / (1 + mass)


def _delivery(history: list[Document]) -> float:
    """Estimate service from paid nonfirm attempts alone, including failures."""
    observed = [e["success"] for e in history[-96:] if not e["firm"]]
    if not observed:
        # Balance service at entry. With local feedback but no service sample,
        # allow one repeat of the same opportunity. If the first probe fails
        # we can take the firm alternative on the repeat. At p=1/2 this gives
        # the break-even weight 2p/(1+p) against taking that alternative twice.
        return 2 / 3 if history else 0.5
    yes = mass = 0.0
    for age, success in enumerate(reversed(observed)):
        weight = 0.5 ** (age / 6)
        yes += success * weight
        mass += weight
    return (0.5 + yes) / (1 + mass)


def _branches(fork: rival._Fork, size: int, count: int, room: int) -> list[Branch]:
    """Mix shared and independent outcomes for rows awaiting the same source."""
    outcomes = fork.outcomes
    values = [
        tuple(o.value if mask & o.pages == o.pages else 0.0 for mask in range(count))
        for o in outcomes
    ]
    if len(outcomes) != 2 or size == 1 or room <= 2:
        return [
            (o.probability, tuple(size * v for v in row))
            for o, row in zip(outcomes, values, strict=True)
        ]
    # One alias may determine a whole cohort, or split it across registers.
    # Average these possibilities, using up to four equal-sized subgroups.
    n = min(room - 1, size, 4)
    p = outcomes[0].probability
    a, b = values
    branches = []
    for k in range(n + 1):
        shared = p if k == n else 1 - p if k == 0 else 0.0
        independent = comb(n, k) * p**k * (1 - p) ** (n - k)
        payoff = tuple(size * (k * x + (n - k) * y) / n for x, y in zip(a, b, strict=True))
        branches.append(((shared + independent) / 2, payoff))
    return branches


def _buy(
    groups: Counter[rival._Fork],
    affordable: set[int],
    prices: dict[int, int],
    order: list[int],
    soft: int,
    chance: float,
) -> int:
    """Maximize average final coverage, breaking ties by cost and request count."""
    count = 1 << len(prices)
    fixed = [0.0] * count
    active = []
    room = 256
    for fork, size in groups.most_common():
        if fork.reveal and 1 < len(fork.outcomes) <= room:
            branches = _branches(fork, size, count, room)
            active.append((fork, branches))
            room //= len(branches)
        else:
            # Retain every row's marginal utility beyond the joint branch cap.
            for o in fork.outcomes:
                fixed[o.pages] += size * o.probability * o.value
    for bit in prices:
        for mask in range(count):
            if mask & bit:
                fixed[mask] += fixed[mask ^ bit]

    @cache
    def solve(won: int, used: int, seen: tuple[int, ...]) -> tuple[float, float, float, int]:
        score = fixed[won]
        for i, (fork, branches) in enumerate(active):
            if seen[i]:
                score += branches[seen[i] - 1][1][won]
            elif won & fork.reveal == fork.reveal or (fork.partial and won & fork.reveal):
                rows = cost = queries = 0.0
                for j, (probability, _) in enumerate(branches, 1):
                    state = seen[:i] + (j,) + seen[i + 1 :]
                    a, b, c, _ = solve(won, used, state)
                    rows += probability * a
                    cost += probability * b
                    queries += probability * c
                return rows, cost, queries, 0
        best = (round(score, 9), 0.0, 0.0, 0)
        for bit in order:
            paid = used | bit
            if bit & used or paid not in affordable:
                continue
            rows, cost, queries, _ = solve(won | bit, paid, seen)
            if bit == soft:
                other, waste, attempts, _ = solve(won, paid, seen)
                rows = chance * rows + (1 - chance) * other
                cost = chance * cost + (1 - chance) * waste
                queries = chance * queries + (1 - chance) * attempts
            rank = round(rows, 9), round(cost - prices[bit], 9), round(queries - 1, 9)
            if rank > best[:3]:
                best = (*rank, bit)
        return best

    result = solve(0, 0, (0,) * len(active))[-1]
    solve.cache_clear()
    return result


def choose(
    allowed: Document,
    packet: Document,
    rows: list[competitor.Row],
    tried: dict[str, bool],
    prior: list[Document],
    episodes: list[rival.Episode],
    recent: list[rival.Episode],
    plan: Document,
    initial: list[rival.Signals],
    advice: list[Document],
    now: int,
    extra: list[Comparison],
) -> str | None:
    """Select one affordable request using only the current released prefix."""
    slots = min(
        allowed["queries"] - len(tried),
        allowed["limit"] - len(packet["materials"]) - sum(not ok for ok in tried.values()),
    )
    budget = min(allowed["budget"] - plan["spent"], allowed["expires"] - now)
    if min(slots, budget) <= 0:
        return None
    db = competitor._Index(allowed, packet, rows)
    pool = set(allowed["available"]).difference(tried, db.available)
    pages = sorted(p for p in pool if db.catalog[p]["cost"] <= budget)
    if len(pages) > 6 or sum(not db.catalog[p]["firm"] for p in pages) > 1:
        return competitor.choose(allowed, packet, rows, tried, prior)
    bits = {p: 1 << i for i, p in enumerate(pages)}
    soft = sum(b for p, b in bits.items() if not db.catalog[p]["firm"])
    prices = {b: db.catalog[p]["cost"] for p, b in bits.items()}
    affordable = {
        m
        for m in range(1 << len(bits))
        if m.bit_count() <= slots and sum(v for b, v in prices.items() if b & m) <= budget
    }

    profiles: dict[tuple[tuple[str, bool], ...], tuple[float, float, float]] = {}
    wanted: dict[str, set[steward.Role]] = defaultdict(set)
    routes = []
    reveals = set()
    for row, decision, signal in zip(rows, plan["decisions"], initial, strict=True):
        if decision["action"] != "hold" or not decision["needs"]:
            continue
        key = tuple(sorted(signal.items()))
        if key not in profiles:
            mean = _support(signal, episodes, recent, extra)
            role = _role(signal)
            # Forecast three states separately. Only a positive override can
            # rescue an absent default. A visible one usually survives. Where
            # the initial policy itself was conditional, retain its practice
            # rate even if a newly revealed branch now requires an election.
            low = mean if role == "election" else min(1 / 3, mean / 2)
            high = mean if role == "default" else (3 + mean) / 4
            if role == "conditional":
                low = (3 * mean + low) / 4
            profiles[key] = low, mean, high
        case = rival._Roles(db, row)
        route = rival._forecast(case, bits, affordable, profiles[key])
        if route is None:
            continue
        if len(decision.get("paths", ())) > 1:
            reveals.update(case.primary)
        demands = steward._demands(case)
        for page in case.primary:
            wanted[page].update(demands)
        routes.append((route, case.primary, demands))

    groups: Counter[rival._Fork] = Counter()
    for route, missing, demands in routes:
        # A single page cannot supply two different named histories. A hole
        # in a released history is weak evidence against a further partition.
        weight = 1.0
        if demands:
            weight = min(1.0, sum(1 / len(wanted[p]) for p in sorted(missing)))
            if any(t in db.tables for t in demands):
                weight *= 0.25
        outcomes = tuple(
            rival._Outcome(o.pages, o.value * weight, o.probability) for o in route.outcomes
        )
        groups[rival._Fork(route.reveal, outcomes, route.partial)] += 1
    if not groups:
        return None

    # Only equal terminal forecasts, charges and attempt counts reach this
    # order. Prefer a firm identity reveal to a speculative register. Imported
    # last-page advice can separate peers but never veto a live alternative.
    live = [p for p, b in bits.items() if any(o.pages & b for f in groups for o in f.outcomes)]
    kinds = options(packet, plan) if advice else {}
    present = {kinds.get(p) for p in live}
    preferred = {r["prefer"] for r in advice if r["avoid"] in present}

    def priority(page: str) -> tuple[bool, float, bool, bool, float]:
        bit = bits[page]
        reveal = sum(n for f, n in groups.items() if f.reveal & bit)
        count = sum(n for f, n in groups.items() if any(o.pages & bit for o in f.outcomes))
        return (
            page in reveals and db.catalog[page]["firm"],
            reveal / prices[bit],
            kinds.get(page) in preferred,
            page in db.files,
            count / prices[bit],
        )

    order = [bits[p] for p in sorted(live, key=priority, reverse=True)]
    choice = _buy(groups, affordable, prices, order, soft, _delivery(prior))
    return pages[choice.bit_length() - 1] if choice else None
