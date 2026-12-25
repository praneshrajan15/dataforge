"""Optional last-request advice from paired, independently checked practice runs."""

from collections import defaultdict
from typing import Any

from dataforge.evidence import chains
from dataforge.evidence.authority import Record, fields, require
from dataforge.evidence.strategy import next_page

KINDS = ("measured", "register", "lookup", "linked", "other")


def validate(rules: Any) -> list[Record]:
    """Accept only distinct, directed pairs of structural roles."""
    if not isinstance(rules, list) or len(rules) > 4:
        raise ValueError("Invalid pair profile.")
    seen = set()
    for rule in rules:
        fields(rule, "prefer avoid")
        a, b = rule["prefer"], rule["avoid"]
        require(a in KINDS and b in KINDS and a != b, "Invalid comparison.")
        key = tuple(sorted((a, b)))
        require(key not in seen, "Duplicate comparison.")
        seen.add(key)
    return rules


def fit(samples: list[dict[str, int] | None]) -> list[Record]:
    """Compare verified gains over stopping on matched, complete synthetic copies.

    The caller owns matching, authorization and reader checks. An incomplete
    comparison occupies its time slot but supplies no sign or magnitude.
    """
    split = len(samples) * 2 // 3
    groups: dict[tuple[str, str], list[list[int]]] = {}
    for i, sample in enumerate(samples):
        if sample is None:
            continue
        require(
            isinstance(sample, dict) and len(sample) == 2 and set(sample) <= set(KINDS),
            "Need two different roles.",
        )
        require(all(type(n) is int and 0 <= n <= 512 for n in sample.values()), "Invalid gain.")
        a, b = sorted(sample)
        groups.setdefault((a, b), [[], []])[int(i >= split)].append(sample[a] - sample[b])
    rules = []
    for (a, b), (train, check) in sorted(groups.items()):
        if len(train) < 2 or not check:
            continue
        sign = 1 if sum(train) > 0 else -1
        if sign * sum(train) > 0 and min(sign * y for y in check) > 0:
            prefer, avoid = (a, b) if sign > 0 else (b, a)
            rules.append({"prefer": prefer, "avoid": avoid})
    return validate(rules[:4])


def options(packet: Record, plan: Record) -> dict[str, str]:
    """Classify firm pages that can finish a proof without any other purchase."""
    book = packet["charter"]["body"]
    kinds: dict[str, set[str]] = defaultdict(set)
    for row, signal in zip(plan["decisions"], chains.describe(packet, plan), strict=True):
        if len(row["needs"]) != 1 or row.get("paths", [[]]) != [[]]:
            continue
        page = row["needs"][0]
        # The charter may name a register member outside the purchasable inventory.
        if page in plan["replies"] or not book["catalog"].get(page, {}).get("firm"):
            continue
        if page not in book["files"]:
            kind = "register"
        elif signal["measured"]:
            kind = "measured"
        elif signal["linked"] or any(p in plan["replies"] for p, _ in row["citations"]):
            kind = "linked"
        elif signal["lookup"]:
            kind = "lookup"
        else:
            kind = "other"
        kinds[page].add(kind)
    return {p: next(iter(v)) for p, v in kinds.items() if len(v) == 1}


def retired(events: list[Record]) -> set[str]:
    """Remember observed zero yields across the active receipt chain."""
    return {e["pair_role"] for e in events if e.get("pair_miss") is True}


def choose(
    permit: Record,
    packet: Record,
    plan: Record,
    rules: list[Record],
    now: int,
    advice: list[Record],
) -> tuple[str, Record] | None:
    """Discount a losing route only in a final, equal-price contest."""
    base = next_page(permit, packet, plan, rules, now)
    if base is None or not advice:
        return base
    seen = plan["replies"]
    slots = min(permit["queries"], permit["limit"] - len(packet["materials"])) - len(seen)
    budget = min(permit["budget"] - plan["spent"], permit["expires"] - now)
    catalog = packet["charter"]["body"]["catalog"]
    pool = set(permit["available"]) - seen.keys()
    prices = sorted(catalog[p]["cost"] for p in pool)
    if len(prices) < 2 or (slots > 1 and sum(prices[:2]) <= budget):
        return base
    first, event = base
    classes = options(packet, plan)
    for rule in validate(advice):
        if classes.get(first) not in rule.values():
            continue
        contest = {
            p: kind
            for p, kind in classes.items()
            if p in pool and catalog[p]["cost"] == event["cost"] and kind in rule.values()
        }
        if set(contest.values()) != set(rule.values()):
            continue
        weights = [
            4 if any(contest.get(p) == rule["avoid"] for p in row["needs"]) else 8
            for row in plan["decisions"]
        ]
        alternate = next_page(permit, packet, plan, rules, now, estimates=weights)
        if alternate is None or contest.get(alternate[0]) != rule["prefer"]:
            continue
        page, details = alternate
        return page, {**details, "pair_role": rule["prefer"], "rule": rule, "baseline": first}
    return base
