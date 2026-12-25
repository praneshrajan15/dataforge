"""Learn bounded estimates of whole-proof yield, outside the evidence receiver."""

from __future__ import annotations

from collections import Counter
from itertools import combinations
from typing import Any

from dataforge.evidence.authority import Record, digest, fields, require, tick, wire

SIGNALS = (
    "existing",
    "optional",
    "lookup",
    "measured",
    "blank",
    "conditional",
    "primary",
    "register",
    "joint",
    "long",
    "shared",
    "costly",
    "uncertain",
    "multiple",
    "narrow",
    "linked",
)
Signals = dict[str, bool]
Pattern = tuple[tuple[str, bool], ...]


def describe(packet: Record, plan: Record) -> list[Signals]:
    """Describe the entire visible path before any of its pages are released."""
    body = packet["charter"]["body"]
    primary = set(body["files"])
    catalog = body["catalog"]
    documents = {
        digest(wire(m["body"])): m["body"]["text"].splitlines() for m in packet["materials"]
    }
    rows = plan["decisions"]
    frequency = Counter(page for row in rows for page in row["needs"])
    result = []
    for row in rows:
        required = set(row["needs"])
        possible = set(required)
        lengths = []
        for path in row.get("paths", [[]]):
            bundle = required.union(path)
            if bundle <= catalog.keys():
                possible.update(bundle)
                lengths.append((len(bundle), len(bundle - primary)))
        length, registers = min(lengths, default=(len(required), len(required - primary)))
        lines = []
        linked = False
        for origin, position in row["citations"]:
            if origin not in documents:
                continue
            text = documents[origin]
            if text[0].startswith("From "):
                lines.append(text[position - 1].partition(", ")[2])
            elif text[0].startswith("from,until,"):
                linked = True
        result.append(
            {
                "existing": bool(row["old"]),
                "optional": any(" is optional unless " in line for line in lines),
                "lookup": any(line.startswith("take ") for line in lines),
                "measured": any(line.startswith("calculate ") for line in lines),
                "blank": any(line.startswith("leave ") for line in lines),
                "conditional": len(row.get("paths", [])) > 1,
                "primary": bool(required & primary),
                "register": bool(possible - primary),
                "joint": length >= 2,
                "long": length >= 3,
                "shared": any(frequency[p] > 1 for p in required),
                "costly": any(catalog[p]["cost"] > 1 for p in required if p in catalog),
                "uncertain": any(not catalog[p]["firm"] for p in possible if p in catalog),
                "multiple": registers >= 2,
                "narrow": any(len(catalog[p]["scope"]) > 1 for p in required & primary),
                "linked": linked,
            }
        )
    return result


def observe(initial: Record, final: Record, signals: list[Signals]) -> Record:
    """Give each initially pending row one terminal observation or censor it.

    Acquiring a prerequisite with no immediate effect is not a negative label.
    A missing applicable register, failed release or denied write is unobserved.
    """
    delivered = {k for k, v in final["replies"].items() if v != "unavailable"}
    groups: dict[Pattern, Record] = {}
    censored = 0
    for before, after, tests in zip(initial["decisions"], final["decisions"], signals, strict=True):
        require(before["key"] == after["key"], "Changed inquiry population.")
        if not before["needs"]:
            continue
        ready = after["action"] in {"repair", "preserve"}
        observed = (
            set(before["needs"]) <= delivered
            and not after["needs"]
            and not after["questions"]
            and not after["reason"].startswith("missing permission")
        )
        if not ready and not after["channels"]:
            # A blocked join may never resolve which exception branch applies.
            observed &= all(set(path) <= delivered for path in before.get("paths", []))
        if not observed:
            censored += 1
            continue
        key = tuple(sorted(tests.items()))
        group = groups.setdefault(key, {"signals": tests, "total": 0, "verified": 0, "repairs": 0})
        group["total"] += 1
        group["verified"] += int(ready)
        group["repairs"] += int(after["action"] == "repair")
    return {"observed": [groups[key] for key in sorted(groups)], "censored": censored}


def validate(rules: Any) -> list[Record]:
    """Accept only short structural predicates and quantized completion rates."""
    if not isinstance(rules, list) or len(rules) > 4:
        raise ValueError("Invalid chain profile.")
    seen = set()
    for rule in rules:
        fields(rule, "when units")
        when = rule["when"]
        require(
            isinstance(when, dict)
            and 1 <= len(when) <= 3
            and set(when) <= set(SIGNALS)
            and all(type(v) is bool for v in when.values())
            and 1 <= tick(rule["units"]) <= 7
            and wire(when) not in seen,
            "Invalid chain preference.",
        )
        seen.add(wire(when))
    return rules


def weights(signals: list[Signals], rules: list[Record]) -> list[int]:
    """Estimate potential in eighths. An unsupported class retains its full weight."""
    validate(rules)
    return [
        next((r["units"] for r in rules if r["when"].items() <= test.items()), 8)
        for test in signals
    ]


def learn(episodes: list[list[Record]]) -> Record:
    """Select short decision lists on chronological episode splits.

    Compare observed fractions among completed chains. Each episode supplies
    at most one vote per distinct structure. Keep an ordered rule only when
    it reduces squared error on both portions and exhibits a stable contrast.
    No missing outcomes or contents of unopened pages are imputed.
    """
    window = episodes[-16:]
    split = len(window) * 2 // 3
    report: Record = {
        "training": split,
        "challenge": len(window) - split,
        "rules": [],
        "support": [],
        "candidates": 0,
    }
    if split < 2:
        return report
    # Collapse identical structural tests. The outcome unit is a complete
    # episode fraction, so copying an entire export cannot amplify its vote.
    samples: dict[Pattern, list[tuple[int, int]]] = {}
    for i, episode in enumerate(window):
        for group in episode:
            key = tuple(sorted(group["signals"].items()))
            rate = (64 * group["verified"] + group["total"] // 2) // group["total"]
            samples.setdefault(key, []).append((i, rate))
    if len(samples) > 128:
        report["limit"] = "structural classes"
        return report
    remaining = set(samples)
    index: dict[Pattern, set[Pattern]] = {}
    for key, values in samples.items():
        if any(i < split and y < 64 for i, y in values):
            for size in (1, 2, 3):
                for condition in combinations(key, size):
                    index.setdefault(condition, set())
    for key in samples:
        for size in (1, 2, 3):
            for condition in combinations(key, size):
                if condition in index:
                    index[condition].add(key)
    report["candidates"] = len(index)
    for _ in range(4):
        best = None
        for condition, matched in index.items():
            hits = remaining & matched
            others = remaining - hits
            if not hits or not others:
                continue
            positive = [pair for k in hits for pair in samples[k]]
            negative = [pair for k in others for pair in samples[k]]
            train = [y for i, y in positive if i < split]
            if len({i for i, _ in positive if i < split}) < 2:
                continue
            # One virtual successful chain shrinks estimates towards the
            # original planner. Never drop even a very poor route entirely.
            units = max(1, min(7, round((sum(train) + 64) / (8 * (len(train) + 1)))))
            support = []
            improvements = []
            for early in (True, False):
                left = [y for i, y in positive if (i < split) == early]
                right = [y for i, y in negative if (i < split) == early]
                if not left or not right or sum(left) / len(left) + 8 > sum(right) / len(right):
                    break
                gain = sum((64 - y) ** 2 - (8 * units - y) ** 2 for y in left)
                if gain <= 0:
                    break
                improvements.append(gain)
                support.append([len(left), sum(left), len(right), sum(right), gain])
            if len(improvements) != 2:
                continue
            # When two equally short rules predict equally well, prefer
            # what the notice requires to a proxy for the shape of storage.
            modes = {"optional", "blank", "lookup", "measured"}
            direct = sum(key in modes and value for key, value in condition)
            rank = min(improvements), -len(condition), direct, condition
            if best is None or rank > best[0]:
                best = rank, hits, units, support
        if best is None:
            break
        rank, covered, units, support = best
        report["rules"].append({"when": dict(rank[-1]), "units": units})
        report["support"].append(support)
        remaining -= covered
    return report


def adapt(episodes: list[list[Record]], imported: list[Record]) -> Record:
    """Prefer local evidence and retire imported predictions contradicted on this site."""
    validate(imported)
    report = learn(episodes)
    active = list(report["rules"])
    retired = []
    for i, rule in enumerate(imported):
        when = rule["when"]
        error = 0
        observed = 0
        for episode in episodes[-16:]:
            for group in episode:
                if when.items() <= group["signals"].items():
                    observed += 1
                    y = round(64 * group["verified"] / group["total"])
                    error += (8 * rule["units"] - y) ** 2 - (64 - y) ** 2
        if observed and error >= 0:
            retired.append(i)
        elif len(active) < 4 and all(other["when"] != when for other in active):
            active.append(rule)
    return {"local": report, "retired": retired, "active": active}
