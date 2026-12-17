"""Independent, full-rebuild comparator for the synthetic continuity report."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from itertools import product


def _policies(charter, glossary):
    domains = {
        "population": ("active", "head", "entry"),
        "exception": ("all", "omit", "rescue"),
        "gap": (0, 2, 99),
        "grain": ("unit", "site"),
    }
    for source in (charter, glossary):
        for name, value in source.items():
            options = domains.get(name)
            if not options or type(value) is not type(options[0]) or value not in options:
                return None
    return [
        rule
        for rule in product(*domains.values())
        if all(
            charter.get(k, v) == glossary.get(k, v) == v for k, v in zip(domains, rule, strict=True)
        )
    ]


def _allocations(data):
    """Allocate successors before filtering out any report rows."""
    opened = {unit: start for unit, _, start, _, _ in data["units"]}
    last = {parent: end for parent, end, _ in data["parents"]}
    choices = defaultdict(set)
    for parent, unit in data["edges"]:
        if last[parent] < opened[unit]:
            choices[parent].add(unit)

    slots = []
    for parent, _, state in sorted(data["parents"]):
        if state == "no":
            continue
        options = [(parent, unit) for unit in sorted(choices[parent])]
        if state == "maybe":
            options.append(None)
        slots.append(options)
    for assignment in product(*slots):
        pairs = tuple(pair for pair in assignment if pair is not None)
        gaps = {unit: opened[unit] - last[parent] - 1 for parent, unit in pairs}
        if len(gaps) == len(pairs):
            yield pairs, gaps


def _report(data, gaps, rule):
    population, exception, limit, grain = rule
    end = data["end"]
    counts = {}
    starts = {}
    keys = set()
    for unit, site, opened, closed, flag in data["units"]:
        counts.setdefault(site, 0)
        starts.setdefault(site, set())
        if population == "head":
            include = opened <= end <= closed
        elif population == "entry":
            include = 1 <= opened <= end
        else:
            include = opened <= end and closed >= 1
        continued = unit in gaps and gaps[unit] <= limit
        exempt = exception == "rescue" and continued
        if not include or (flag and exception != "all" and not exempt):
            continue
        key = unit if grain == "unit" else site
        keys.add(key)
        counts[site] += 1
        if not continued:
            starts[site].add(key)

    # Each key belongs to a single site under either grouping.
    total = sum(map(len, starts.values()))
    return {
        "episodes": sum(counts.values()),
        "starts": total,
        "rate": 10000 * total // len(keys) if keys else None,
        **{"local" + site: n for site, n in counts.items()},
        **{"new" + site: len(group) for site, group in starts.items()},
    }


def _test(pairs, test):
    parent, target = test
    return any(p == parent and target in ("*", u) for p, u in pairs)


def _recommend(x, fixed):
    """Optimize over allocations, keeping only guaranteed facts per allocation."""
    offers = sorted(
        (o for o in x["menu"] if o["purpose"] == "report" and o["id"] not in x["answers"]),
        key=lambda o: o["id"],
    )

    def choose(pool, available, now, cost, reads):
        certain = set.intersection(*(fixed[pairs] for pairs in pool))
        prior = sum(name.startswith("prior") for name, _ in certain)
        best = (
            prior if now <= x["decision_due"] else 0,
            len(certain) - prior if now <= x["due"] else 0,
            -cost,
            -reads,
        )
        pick = None
        for i, offer in enumerate(available):
            spent = cost + offer["cost"]
            finish = now + offer["delay"]
            if spent > x["budget"] or finish >= offer["until"] or finish > x["horizon"]:
                continue
            yes = {pairs for pairs in pool if _test(pairs, offer["test"])}
            branches = [yes, pool - yes]
            if offer.get("uncertain"):
                branches.append(pool)
            rest = available[:i] + available[i + 1 :]
            score = min(
                choose(branch, rest, finish, spent, reads + 1)[0]
                for branch in branches
                if branch
            )
            if score > best:
                best, pick = score, offer["id"]
        return best, pick

    return choose(set(fixed), offers, x["now"], 0, 0)[1]


def solve(x: dict) -> dict:
    """Reconstruct a report or choose the next evidence request from this snapshot."""
    rules = _policies(x["policy"], x["glossary"])
    if rules is None:
        return {"hold": "scope"}
    for example in x["past"]:
        data = example["data"]
        observed = example["observed"].items()
        alternatives = list(_allocations(data))
        rules = [
            rule
            for rule in rules
            if any(observed <= _report(data, gaps, rule).items() for _, gaps in alternatives)
        ]
    if not rules:
        return {"hold": "conflict"}

    fixed = {}
    worlds = []
    claims = defaultdict(set)
    for pairs, gaps in _allocations(x["live"]):
        if any(
            x["answers"].get(o["id"], "unknown")
            not in ("unknown", "yes" if _test(pairs, o["test"]) else "no")
            for o in x["menu"]
        ):
            continue
        links = [list(pair) for pair in pairs]
        for rule in rules:
            row = _report(x["live"], gaps, rule)
            for decision, metric, cutoff, old in x["prior"]:
                value = row[metric]
                row["prior" + decision] = None if value is None else int((value >= cutoff) != old)
            worlds.append([*rule, links])
            for name, value in row.items():
                claims[name].add(value)
            if pairs in fixed:
                fixed[pairs].intersection_update(row.items())
            else:
                fixed[pairs] = {(k, v) for k, v in row.items() if v is not None}
    if not worlds:
        return {"hold": "conflict"}
    question = _recommend(x, fixed)
    if question is not None:
        return {"ask": question}
    return {
        "worlds": worlds,
        "claims": {k: sorted(v, key=lambda n: -1 if n is None else n) for k, v in claims.items()},
    }


if __name__ == "__main__":
    json.dump(solve(json.load(sys.stdin)), sys.stdout, sort_keys=True)
