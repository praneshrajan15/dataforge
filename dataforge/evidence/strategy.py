"""Learn conditional inquiry preferences. No business identifiers enter the grammar."""

from __future__ import annotations

from collections import Counter
from itertools import combinations
from typing import Any

from dataforge.evidence.authority import Record, require

# Only these structural predicates and their complements can reach another installation.
FEATURES = ("primary", "firm", "shared", "cheap", "joint", "after_failure", "after_primary")
Rule = tuple[tuple[str, bool], ...]


def _features(event: Record) -> dict[str, bool]:
    return {
        "primary": bool(event["primary"]),
        "firm": bool(event["firm"]),
        "shared": event["size"] > 1,
        "cheap": event["cost"] == 1,
        "joint": bool(event.get("joint")),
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


def discover(history: list[Record]) -> list[Record]:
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
    if len(challenge) < 4:
        return []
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
    # Prefer the simplest rule on equal support. Rebuilding retires stale rules.
    return [{"when": dict(rule)} for _, _, rule in sorted(ranked, reverse=True)[:4]]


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


def next_page(
    permit: Record, packet: Record, plan: Record, rules: list[Record], now: int
) -> tuple[str, Record] | None:
    """Search complete bundles under both allowances and adapt after each observed reply."""
    book = packet["charter"]["body"]
    terms = book["catalog"]
    seen = plan["replies"]
    primary = set(book["files"])
    eligible = set(permit["available"]) - seen.keys()
    budget = min(permit["budget"] - plan["spent"], permit["expires"] - now)
    slots = min(permit["queries"], permit["limit"] - len(packet["materials"])) - len(seen)
    if not slots or budget <= 0:
        return None
    needs = Counter(
        frozenset(row["needs"])
        for row in plan["decisions"]
        if row["needs"] and set(row["needs"]) <= eligible
    )
    pages = sorted(set().union(*needs))
    events = {}
    priority = {}
    for page in pages:
        price = terms[page]["cost"]
        involved = [group for group in needs if page in group]
        count = sum(needs[group] for group in involved)
        event = {
            "size": count,
            "primary": page in primary,
            "cost": price,
            "firm": terms[page]["firm"],
            "joint": any(len(group) > 1 for group in involved),
            "after_failure": "unavailable" in seen.values(),
            "after_primary": bool(seen.keys() & primary),
        }
        tests = _features(event)
        matches = [
            i for i, r in enumerate(validate(rules)) if _fires(tuple(r["when"].items()), tests)
        ]
        events[page] = {**event, "matches": matches}
        priority[page] = sum(4 - i for i in matches)
    # Optimize firm complete evidence sets before speculative ones. A released
    # document may still be inconclusive. This is no guarantee of a repair.
    best: tuple[int, ...] = (0, 0, 0, 0)
    chosen = ()
    for n in range(1, min(slots, len(pages)) + 1):
        for group in combinations(pages, n):
            cost = sum(terms[p]["cost"] for p in group)
            if cost > budget:
                continue
            ready = [g for g in needs if g.issubset(group)]
            firm = sum(needs[g] for g in ready if all(terms[p]["firm"] for p in g))
            reach = sum(needs[g] for g in ready)
            useful = set().union(*ready)
            score = (firm, reach, sum(priority[p] for p in useful), -cost)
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

    choice = max(chosen, key=order)
    return choice, {**events[choice], "firm_sets": best[0], "reachable": best[1]}
