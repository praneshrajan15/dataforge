"""Adaptive native comparison on the bounded signed dispatch catalog.

Reuse the independent temporal joins, role checks and conditional forecasts
of the maintained rival. Optimize expected terminal coverage over both service
states. The only shared learning input besides receipt summaries is a short
list of structural preferences. This policy has no write interface.
"""

from collections import Counter, defaultdict
from functools import cache

import competitor
import rival

from dataforge.evidence.forks import options

Document = competitor.Document
Role = tuple[str, ...]


def _delivery(prior: list[Document]) -> float:
    """Start balanced. Update from local attempts including charged failures."""
    yes, mass = 0.5, 1.0
    for age, event in enumerate(reversed(prior[-96:])):
        if not event["firm"]:
            weight = 0.5 ** (age / 12)
            mass += weight
            yes += weight * event["success"]
    return yes / mass


def _rates(
    practice: list[rival.Episode], recent: list[rival.Episode], signals: rival.Signals
) -> tuple[float, float, float]:
    """Decay site-specific feedback, capping correlated evidence per export."""
    low, middle, high = rival._rates(practice, 0, signals)
    gain = mass = 0.0
    for age, batch in enumerate(reversed(recent[-16:])):
        total = success = 0.0
        for group in batch:
            other = group["signals"]
            if rival._kind(other) == rival._kind(signals) and group["total"]:
                similarity = 0.5 ** sum(other[k] != v for k, v in signals.items())
                total += similarity
                success += similarity * group["verified"] / group["total"]
        discount = 0.5 ** (age / 3) / max(1, total)
        gain += success * discount
        mass += total * discount

    # An initial path class can mix blocked and viable defaults. Local
    # completions of that class inform the unresolved case most strongly.
    election = signals["optional"] and signals["existing"]
    ordinary = signals["blank"] or (signals["optional"] and not signals["existing"])
    return (
        (low + gain) / (1 + mass) if election else low,
        (middle + gain) / (1 + mass),
        (high + gain) / (1 + mass) if ordinary or not signals["primary"] else high,
    )


def _demands(case: rival._Roles) -> set[Role]:
    """Find still-needed source roles for a known, uncontested default."""
    fixed, pending = case._lookup("policy")
    if len(fixed) != 1 or pending or not case.primary:
        return set()
    clause, channels = fixed[0]
    for channel in channels:
        if case.db.required.get(channel) != case.db.registers[channel] or any(
            case._lookup(("decisions", channel))
        ):
            return set()
    name = clause.split()[-1]
    if clause.startswith("take "):
        table = ("history", name)
        return set() if any(case._lookup(table)) else {table}
    if not clause.startswith("calculate "):
        return set()
    samples, uncertain = case._lookup(("readings", name))
    if uncertain:
        return set()
    if not samples:
        return {("readings", name)}
    reading = samples[0]
    scale = ("scale", reading["instrument"], reading["lot"], reading["unit"])
    # One calibration document can contain many instruments and lots.
    return set() if any(case._lookup(scale)) else {("scale",)}


def _plan(
    groups: Counter[rival._Fork],
    prices: dict[int, int],
    affordable: set[int],
    soft: int,
    chance: float,
    order: list[int],
) -> int:
    """Compare full continuations, averaging only revelations available at each step."""
    fixed, forks = rival._compress(groups, 1 << len(prices))

    @cache
    def solve(won: int, used: int, seen: tuple[int, ...]) -> tuple[float, float, float, int]:
        value = fixed[won]
        for i, fork in enumerate(forks):
            if seen[i]:
                result = fork.outcomes[seen[i] - 1]
                if result.pages & won == result.pages:
                    value += result.value
            elif won & fork.reveal == fork.reveal or (fork.partial and won & fork.reveal):
                mean = cost = queries = 0.0
                for j, result in enumerate(fork.outcomes, 1):
                    state = seen[:i] + (j,) + seen[i + 1 :]
                    a, b, c, _ = solve(won, used, state)
                    mean += a * result.probability
                    cost += b * result.probability
                    queries += c * result.probability
                return mean, cost, queries, 0
        # Stopping retains every already covered decision at no further cost.
        best = (round(value, 9), 0.0, 0.0, 0)
        for bit in order:
            new = used | bit
            if used & bit or new not in affordable:
                continue
            gain, cost, queries, _ = solve(won | bit, new, seen)
            if bit == soft:
                other, waste, attempts, _ = solve(won, new, seen)
                gain = chance * gain + (1 - chance) * other
                cost = chance * cost + (1 - chance) * waste
                queries = chance * queries + (1 - chance) * attempts
            score = round(gain, 9), round(cost - prices[bit], 9), round(queries - 1, 9)
            if score > best[:3]:
                best = (*score, bit)
        return best

    first = solve(0, 0, (0,) * len(forks))[-1]
    solve.cache_clear()
    return first


def choose(
    grant: Document,
    packet: Document,
    rows: list[competitor.Row],
    tried: dict[str, bool],
    prior: list[Document],
    practice: list[rival.Episode],
    recent: list[rival.Episode],
    plan: Document,
    initial_signals: list[rival.Signals],
    advice: list[Document] | None = None,
) -> str | None:
    """Ask one legal question after accounting for delivery, reuse and competing roles."""
    slots = min(
        grant["queries"] - len(tried),
        grant["limit"] - len(packet["materials"]) - sum(not ok for ok in tried.values()),
    )
    budget = min(grant["budget"], grant["expires"] - grant["as_of"]) - plan["spent"]
    if min(slots, budget) <= 0:
        return None
    db = competitor._Index(grant, packet, rows)
    pool = set(grant["available"]).difference(tried, db.available)
    pages = sorted(p for p in pool if db.catalog[p]["cost"] <= budget)
    if len(pages) > 6 or sum(not db.catalog[p]["firm"] for p in pages) > 1:
        return competitor.choose(grant, packet, rows, tried, prior)
    bits = {p: 1 << i for i, p in enumerate(pages)}
    soft = sum(b for p, b in bits.items() if not db.catalog[p]["firm"])
    prices = {b: db.catalog[p]["cost"] for p, b in bits.items()}
    affordable = {
        m
        for m in range(1 << len(bits))
        if m.bit_count() <= slots and sum(v for b, v in prices.items() if b & m) <= budget
    }
    routes = []
    wanted: dict[str, set[Role]] = defaultdict(set)
    for row, decision, signals in zip(rows, plan["decisions"], initial_signals, strict=True):
        if decision["action"] != "hold":
            continue
        case = rival._Roles(db, row)
        route = rival._forecast(case, bits, affordable, _rates(practice, recent, signals))
        if route is None:
            continue
        demands = _demands(case)
        for page in case.primary:
            wanted[page].update(demands)
        routes.append((route, case.primary, demands))
    if not routes:
        return None

    # A single unknown document cannot simultaneously supply two different
    # named assignments. Forecast a uniform share of each contested slot.
    # A gap in a released named source weakens, but cannot eliminate, the
    # possibility of a further partition of that source.
    classes = options(packet, plan) if advice else {}
    live = {o.pages for f, _, _ in routes for o in f.outcomes if o.pages}
    kinds = {bits[p]: k for p, k in classes.items() if bits.get(p) in live}
    discounted = {r["avoid"] for r in advice or [] if r["prefer"] in kinds.values()}
    groups: Counter[rival._Fork] = Counter()
    for route, missing, demands in routes:
        weight = 1.0
        if demands:
            weight = min(weight, sum(1 / len(wanted[p]) for p in missing))
            if any(t in db.tables for t in demands):
                weight *= 0.25
        # Use the shared pair prior as a modest discount in a direct
        # contest. Never reward a path eliminated by current evidence.
        outcomes = tuple(
            rival._Outcome(
                o.pages,
                o.value * weight * (0.5 if kinds.get(o.pages) in discounted else 1),
                o.probability,
            )
            for o in route.outcomes
        )
        groups[rival._Fork(route.reveal, outcomes, route.partial)] += 1

    def priority(bit: int) -> tuple[float, float]:
        reveal = sum(n for f, n in groups.items() if bit & f.reveal)
        count = sum(n for f, n in groups.items() if any(o.pages & bit for o in f.outcomes))
        return reveal / prices[bit], count / prices[bit]

    order = sorted((b for b in prices if any(m & b for m in live)), key=priority, reverse=True)
    selected = _plan(groups, prices, affordable, soft, _delivery(prior), order)
    return pages[selected.bit_length() - 1] if selected else None
