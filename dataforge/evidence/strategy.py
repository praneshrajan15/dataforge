"""Learn conditional inquiry preferences. No business identifiers enter the grammar."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from itertools import combinations
from math import prod
from typing import Any

from dataforge.evidence.authority import Record, require

# Only these structural predicates and their complements can reach another installation.
FEATURES = (
    "primary",
    "firm",
    "shared",
    "cheap",
    "joint",
    "conditional",
    "after_failure",
    "after_primary",
)
Rule = tuple[tuple[str, bool], ...]


def _features(event: Record) -> dict[str, bool]:
    return {
        "primary": bool(event["primary"]),
        "firm": bool(event["firm"]),
        "shared": event["size"] > 1,
        "cheap": event["cost"] == 1,
        "joint": bool(event.get("joint")),
        "conditional": bool(event.get("conditional")),
        "after_failure": bool(event.get("after_failure")),
        "after_primary": bool(event.get("after_primary")),
    }


def _fires(rule: Rule, features: dict[str, bool]) -> bool:
    return all(features[key] == value for key, value in rule)


def _score(rule: Rule, observations: list[tuple[dict[str, bool], int]]) -> int:
    # Require contrasting evidence, including the cost of unsuccessful investigations.
    selected = [gain for event, gain in observations if _fires(rule, event)]
    n, k = len(observations), len(selected)
    if min(k, n - k) < 2:
        return 0
    return n * sum(selected) - k * sum(gain for _, gain in observations)


def evaluate(history: list[Record]) -> Record:
    """Derive predicates from traces. Reserve the newest third to challenge each rule.

    The action is to explore matching dependencies first, then reconsider on each
    response. Only observed outcomes enter the comparison. No imputed labels.
    """
    observations = [
        (_features(e), min(4, e["gain"]) * 12 // e["cost"] if e["success"] else 0)
        for e in history[-96:]
    ]
    split = len(observations) * 2 // 3
    train, challenge = observations[:split], observations[split:]
    report: Record = {
        "version": 1,
        "training": len(train),
        "challenge": len(challenge),
        "candidates": 0,
        "qualified": 0,
        "rules": [],
        "scores": [],
    }
    if len(challenge) < 4:
        return report
    candidates: set[Rule] = set()
    for features, gain in train:
        if gain:
            for size in range(1, 4):
                candidates.update(combinations(features.items(), size))
    ranked = []
    for rule in candidates:
        training = _score(rule, train)
        if training > 0:
            validation = _score(rule, challenge)
            if validation > 0:
                ranked.append((min(training, validation), -len(rule), rule))
    # Don't give a pattern repeated votes through observationally equivalent tests.
    report.update(candidates=len(candidates), qualified=len(ranked))
    patterns = set()
    for _, _, rule in sorted(ranked, reverse=True):
        mask = tuple(_fires(rule, event) for event, _ in observations)
        if mask in patterns:
            continue
        patterns.add(mask)
        report["rules"].append({"when": dict(rule)})
        report["scores"].append([_score(rule, train), _score(rule, challenge)])
        if len(patterns) == 4:
            break
    return report


def discover(history: list[Record]) -> list[Record]:
    """Transfer only a bounded, literal-free ordering policy."""
    return validate(evaluate(history)["rules"])


def validate(rules: Any) -> list[Record]:
    """Accept no literals, code, identifiers or arbitrary parameters."""
    if not isinstance(rules, list) or len(rules) > 4:
        raise ValueError("Invalid investigation strategy.")
    for item in rules:
        require(isinstance(item, dict) and set(item) == {"when"}, "Unknown strategy action.")
        when = item["when"]
        require(
            isinstance(when, dict)
            and 1 <= len(when) <= 3
            and set(when) <= set(FEATURES)
            and all(type(v) is bool for v in when.values()),
            "Invalid structural test.",
        )
    return rules


def prerequisites(row: Record) -> set[str]:
    """Expose register pages already known to be required before primary delivery."""
    required = set(row["needs"])
    paths = row.get("paths", [])
    if len(paths) == 1:
        required.update(paths[0])
    return required


def next_page(
    permit: Record,
    packet: Record,
    plan: Record,
    rules: list[Record],
    now: int,
    *,
    disabled: int | None = None,
    estimates: list[int] | None = None,
    repairs: list[int] | None = None,
    delivery: float | None = None,
) -> tuple[str, Record] | None:
    """Search complete bundles under both allowances and adapt after each observed reply."""
    book = packet["charter"]["body"]
    terms = book["catalog"]
    seen = plan["replies"]
    primary = set(book["files"])
    eligible = set(permit["available"]) - seen.keys()
    budget = min(permit["budget"] - plan["spent"], permit["expires"] - now)
    slots = min(permit["queries"], permit["limit"] - len(packet["materials"])) - len(seen)
    if slots <= 0 or budget <= 0:
        return None

    def feasible(row: Record) -> bool:
        # At least one complete interpretation must be affordable. A primary
        # page alone is useless if every possible register is out of reach.
        if not row["needs"]:
            return False
        for path in row.get("paths", [[]]):
            bundle = set(row["needs"]).union(path)
            if (
                len(bundle) <= slots
                and bundle <= eligible
                and sum(terms[ref]["cost"] for ref in bundle) <= budget
            ):
                return True
        return False

    values = estimates if estimates is not None else [1] * len(plan["decisions"])
    rows = [
        (row, units) for row, units in zip(plan["decisions"], values, strict=True) if feasible(row)
    ]
    if repairs is not None:
        rows = [({**row, "repair_units": repairs[row["row"]]}, units) for row, units in rows]
    needs: Counter[frozenset[str]] = Counter()
    for row, units in rows:
        needs[frozenset(prerequisites(row))] += units
    pages = sorted(set().union(*needs))
    events = {}
    priority = {}
    for page in pages:
        price = terms[page]["cost"]
        involved = [group for group in needs if page in group]
        count = sum(page in prerequisites(row) for row, _ in rows)
        event = {
            "size": count,
            "primary": page in primary,
            "cost": price,
            "firm": terms[page]["firm"],
            "joint": any(len(group) > 1 for group in involved),
            "conditional": any(page in r["needs"] and len(r.get("paths", [])) > 1 for r, _ in rows),
            "after_failure": "unavailable" in seen.values(),
            "after_primary": bool(seen.keys() & primary),
        }
        tests = _features(event)
        matches = [
            i
            for i, r in enumerate(validate(rules))
            if i != disabled and _fires(tuple(r["when"].items()), tests)
        ]
        events[page] = {**event, "matches": matches}
        priority[page] = sum(4 - i for i in matches)
        if delivery is not None:
            priority[page] = 2 * int(event["conditional"]) + int(event["primary"])
    if not pages:
        return None
    delivered = {p for p, reply in seen.items() if p in primary and reply != "unavailable"}
    choice = _forecast(rows, eligible, terms, slots, budget, priority, delivered, delivery)
    if choice:
        page, floor, mean, expense, projection = choice
        return page, {
            **events[page],
            "firm_sets" if estimates is None else "firm_eighths": floor,
            "mean_sets" if estimates is None else "mean_eighths": mean,
            "mean_cost": expense,
            "projection": projection,
            "search": "conditional",
        }
    # Optimize firm complete evidence sets before speculative ones. A released
    # document may still be inconclusive. This is no guarantee of a repair.
    best: tuple[int, ...] = (0, 0, 0, 0)
    chosen: tuple[str, ...] = ()
    for n in range(1, min(slots, len(pages)) + 1):
        for group in combinations(pages, n):
            cost = sum(terms[p]["cost"] for p in group)
            if cost > budget:
                continue
            ready = [g for g in needs if g.issubset(group)]
            firm = sum(needs[g] for g in ready if all(terms[p]["firm"] for p in g))
            reach = sum(needs[g] for g in ready)
            useful = set().union(*ready)
            score = (firm, reach, -cost, sum(priority[p] for p in useful))
            if score > best:
                chosen, best = group, score
    if not chosen:
        return None

    # Probe dependencies that can invalidate an entire bundle before paying
    # for its other members. A primary can reveal the governing register.
    def order(page: str) -> tuple[int, bool, bool, int]:
        e = events[page]
        return (
            priority[page],
            e["joint"] and not e["firm"],
            e["primary"],
            e["size"] * 12 // e["cost"],
        )

    fallback = max(chosen, key=order)
    return fallback, {
        **events[fallback],
        "firm_sets" if estimates is None else "firm_eighths": best[0],
        "reachable" if estimates is None else "reachable_eighths": best[1],
        "search": "bounded sets",
    }


def _forecast(
    rows: list[tuple[Record, int]],
    allowed: set[str],
    terms: Record,
    slots: int,
    budget: int,
    priority: dict[str, int],
    delivered: set[str],
    delivery: float | None = None,
) -> tuple[str, float, float, float, str] | None:
    """Optimize the next inquiry under success, missing pages and newly revealed clauses.

    Enumerate possible required registers once primary prerequisites are observed.
    The experimental delivery estimate selects mean-first ordering.
    These forecasts never appear as promises about the values on unseen pages.
    """
    # A newly opened primary may supply a dated link for only some rows
    # waiting on the same suffix. A missing citation is a weak signal, never
    # an exclusion. Another partition might still supply a usable link.
    groups: Counter[tuple[frozenset[str], tuple[tuple[str, ...], ...], int, bool]] = Counter()
    interests: Counter[tuple[frozenset[str], tuple[tuple[str, ...], ...], int, bool]] = Counter()
    linked = set()
    for row, units in rows:
        refs = frozenset(row["needs"])
        choices = tuple(tuple(p) for p in row.get("paths", [[]]))
        hit = any(origin in delivered for origin, _ in row.get("citations", []))
        groups[refs, choices, units, hit] += 1
        interests[refs, choices, units, hit] += row.get("repair_units", 0)
        if hit:
            linked.add((refs, choices))
    if not groups or len(groups) > 24:
        return None
    # Sharing a primary page need not mean that two rows take the same
    # conditional branch. Outside the joint search limit, divide the
    # expected workload equally among the possible clauses. The planner
    # must still buy the primary before acting on a contingent register.
    separate = prod(len(opts) ** n for (_, opts, _, _), n in groups.items()) <= 32
    projection = "individual rows" if separate else "balanced clauses"
    # Retain branching for large cohorts by representing each with two
    # equal masses. Resolve their clauses before buying a suffix. Avoid
    # treating a fixed average mix as if it had actually been observed.
    grouped = (
        delivery is not None
        and not separate
        and prod(len(opts) ** min(n, 2) for (_, opts, _, _), n in groups.items()) <= 64
    )
    if grouped:
        separate = True
        projection = "grouped clauses"
    bundles = []
    weights = []
    fractions = []
    for (refs, choices, units, hit), count in groups.items():
        copies = count if separate and len(choices) > 1 else 1
        if grouped:
            copies = min(2, copies)
        bundles.extend([(refs, choices)] * copies)
        fractions.extend([interests[refs, choices, units, hit] / (8 * count)] * copies)
        weak = not hit and (refs, choices) in linked
        weights.extend([units * (count / copies) / (4 if weak else 1)] * copies)
        if weak and "discount" not in projection:
            projection += " with citation discount"
    relevant = set(priority)
    for _, options in bundles:
        for option in options:
            relevant.update(allowed.intersection(option))
    if len(relevant) > 8:
        return None
    # No value is inferred from a page's name. Once any reply arrives the
    # actual interpreter replaces the corresponding hypothetical dependency.
    costs = {k: terms[k]["cost"] for k in relevant}
    pending = tuple(-1 if len(options) > 1 else 0 for _, options in bundles)
    visited = 0

    @lru_cache(maxsize=12000)
    def solve(
        have: frozenset[str], failed: frozenset[str], active: tuple[int, ...]
    ) -> tuple[float, float, float, float, str]:
        nonlocal visited
        visited += 1
        if visited > 12000:
            raise OverflowError
        done = have | failed
        remaining = budget - sum(costs[p] for p in done)
        actions: set[str] = set()
        wins = 0.0
        fixes = 0.0
        for i, (prereqs, options) in enumerate(bundles):
            if not options or prereqs & failed:
                continue
            if separate and active[i] < 0 and prereqs <= have:
                arms = [
                    solve(have, failed, active[:i] + (j,) + active[i + 1 :])
                    for j in range(len(options))
                ]
                return (
                    min(v[0] for v in arms),
                    sum(v[1] for v in arms) / len(arms),
                    sum(v[2] for v in arms) / len(arms),
                    sum(v[3] for v in arms) / len(arms),
                    "",
                )
            if active[i] < 0 and not prereqs <= have:
                paths: tuple[tuple[str, ...], ...] = ((),)
            elif active[i] < 0:
                paths = options
            else:
                paths = (options[active[i]],)
            for path in paths:
                missing = prereqs.union(path) - have
                if not missing:
                    wins += weights[i] / len(paths)
                    fixes += weights[i] * fractions[i] / len(paths)
                elif (
                    missing <= allowed - failed
                    and len(missing) + len(done) <= slots
                    and sum(costs[p] for p in missing) <= remaining
                ):
                    # Probe a determined register first when failure leaves
                    # a better fallback.
                    actions.update(missing)
        best = (wins, float(wins), 0.0, fixes, 0, 0)
        selected = ""
        best_rank = best
        for page in sorted(actions):
            positive = solve(have.union([page]), failed, active)
            floor, mean, expense, benefit, _ = positive
            if not terms[page]["firm"]:
                negative = solve(have, failed.union([page]), active)
                floor = min(floor, negative[0])
                chance = 0.5 if delivery is None else delivery
                mean = chance * mean + (1 - chance) * negative[1]
                expense = chance * expense + (1 - chance) * negative[2]
                benefit = chance * benefit + (1 - chance) * negative[3]
            # Value a cheap early failure that can avoid an entire useless
            # suffix. Never exchange a higher projected floor for lower cost.
            rank = (
                floor,
                mean,
                -costs[page] - expense,
                benefit,
                priority.get(page, 0),
                -costs[page],
            )
            order = rank
            if delivery is not None:
                # Break a tie in projected support and downside with the
                # expected number of actual changes, before comparing prices.
                order = (
                    round(mean, 9),
                    floor,
                    round(benefit, 9),
                    round(rank[2], 9),
                    rank[4],
                    rank[5],
                )
            if order > best_rank and mean > wins:
                best_rank, best, selected = order, rank, page
        return best[0], best[1], -best[2], best[3], selected

    try:
        lower, mean, expense, _, first = solve(frozenset(), frozenset(), pending)
        if first and first in priority:
            return first, lower, mean, expense, projection
        return None
    except OverflowError:
        return None
    finally:
        solve.cache_clear()
