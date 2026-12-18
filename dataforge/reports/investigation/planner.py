"""Exact minimax investigation by feasibility of increasingly demanding guarantees."""

from __future__ import annotations

from functools import lru_cache
from itertools import combinations, product
from typing import Any

from ..assurance.protocol import must

Json = dict[str, Any]
Grid = list[list[Any]]
Amounts = dict[str, int]
Catalog = dict[str, Json]
Score = tuple[int, ...]
Answers = tuple[tuple[int, int], ...]
Worlds = dict[Score, Score]


def enumerate_allocations(grant: Json, event: Json, rows: Grid, facts: Catalog) -> Worlds:
    owners = grant["successors"]
    keys = sorted(facts)
    must(
        len(owners) == 2 and len(set(owners)) == 2 and 0 < len(rows) <= 8 and len(keys) <= 8,
        "finite domain",
    )
    amounts = {k: base + (1 - used) * credit + edit for k, base, credit, used, edit in rows}
    must(
        len(amounts) == len(rows)
        and amounts.keys() == event["rules"].keys()
        and set(event["together"]) <= amounts.keys(),
        "allocation domain",
    )
    outcomes = {}
    for bits in product((0, 1), repeat=len(keys)):
        assignment = dict(zip(keys, bits, strict=True))
        allocation = dict.fromkeys(owners, 0)
        group = set()
        for key, amount in amounts.items():
            expr = event["rules"][key]
            while isinstance(expr, list):
                test, no, yes = expr
                expr = yes if assignment[test] else no
            must(expr in owners, "unknown successor")
            allocation[expr] += amount
            if key in event["together"]:
                group.add(expr)
        if len(group) <= 1 and all(
            lo <= allocation[k] <= hi for k, (lo, hi) in event["bounds"].items()
        ):
            outcomes[bits] = tuple(allocation[o] for o in owners)
    must(outcomes, "contradictory evidence")
    return outcomes


def solve(
    grant: Json, event: Json, facts: Catalog, outcomes: Worlds, start: int, allowance: int
) -> Json:
    """Choose an observation tree. All continuations must satisfy every lower bound."""
    keys = sorted(facts)
    owners = grant["successors"]
    decisions = event["prior"]
    deadlines = sorted({event["due"][d["id"]] for d in decisions})
    end = event["at"] + grant["sla"]
    caps = [sum(event["due"][d["id"]] == t for d in decisions) for t in deadlines] + [2]
    allowed = grant["investigation"]

    @lru_cache(None)
    def domain(observed: Answers) -> tuple[Score, ...]:
        return tuple(bits for bits in outcomes if all(bits[i] == v for i, v in observed))

    @lru_cache(None)
    def known(observed: Answers, now: int) -> Score:
        values = [outcomes[b] for b in domain(observed)]
        score = [0] * len(caps)
        for d in decisions:
            i = owners.index(d["entity"])
            deadline = event["due"][d["id"]]
            if now <= deadline and len({v[i] >= d["threshold"] for v in values}) == 1:
                score[deadlines.index(deadline)] += 1
        if now <= end:
            score[-1] = sum(len(set(col)) == 1 for col in zip(*values, strict=True))
        return tuple(score)

    def feasible(target: list[int], funds: int, count: int) -> list[Any] | None:
        @lru_cache(None)
        def search(observed: Answers, now: int, money: int) -> list[Any] | None:
            if all(x >= y for x, y in zip(known(observed, now), target, strict=True)):
                return []
            if len(observed) >= count or now >= end:
                return None
            for i, k in enumerate(keys):
                f = facts[k]
                finish = max(now, f["opens"]) + f["delay"]
                if (
                    f["purpose"] != allowed["purpose"]
                    or f["state"] != "active"
                    or f["retain"] < grant["audit_until"]
                    or f["cost"] > money
                    or finish >= min(f["until"], grant["expires"])
                    or finish > end
                    or len({b[i] for b in domain(observed)}) < 2
                ):
                    continue
                children = []
                for bit in (0, 1):
                    branch = tuple(sorted((*observed, (i, bit))))
                    child = search(branch, finish, money - f["cost"])
                    if child is None:
                        break
                    children.append(child)
                if len(children) == 2:
                    return [k, *children]
            return None

        return search((), start, funds)

    target = [0] * len(caps)
    for i, cap in enumerate(caps):
        for n in range(cap, 0, -1):
            target[i] = n
            if feasible(target, allowance, len(keys)) is not None:
                break
            target[i] = 0
    for funds in range(allowance + 1):
        if feasible(target, funds, len(keys)) is not None:
            break
    for count in range(len(keys) + 1):
        tree = feasible(target, funds, count)
        if tree is not None:
            return {"tree": tree, "guarantee": target, "cost": funds, "reads": count}
    raise RuntimeError("no certified policy")


def conclude(
    grant: Json, event: Json, facts: Catalog, worlds: Worlds, answers: Amounts
) -> tuple[Json, Json]:
    keys = sorted(facts)
    names = grant["successors"]
    remaining = {
        w: v for w, v in worlds.items() if all(w[keys.index(k)] == b for k, b in answers.items())
    }
    must(remaining, "contradictory evidence")
    limits = {
        n: [min(col), max(col)]
        for n, col in zip(names, zip(*remaining.values(), strict=True), strict=True)
    }
    decision = {}
    for d in event["prior"]:
        lo, hi = limits[d["entity"]]
        level = d["threshold"]
        decision[d["id"]] = (
            "uncertain"
            if lo < level <= hi
            else "unchanged"
            if (lo >= level) == d["outcome"]
            else "changed"
        )
    result = {
        "bounds": limits,
        "exact": {k: a for k, (a, b) in limits.items() if a == b},
        "impact": decision,
        "total": sum(next(iter(remaining.values()))),
    }
    for n in range(len(keys) + 1):
        for subset in combinations(range(len(keys)), n):
            projected: dict[Score, Score] = {}
            if all(
                projected.setdefault(tuple(w[i] for i in subset), v) == v
                for w, v in remaining.items()
            ):
                witnesses = [list(fn(remaining.values())) for fn in (min, max)]
                return result, {
                    "possible": len(remaining),
                    "alternatives": witnesses,
                    "missing": [keys[i] for i in subset],
                }
    raise RuntimeError("insufficient domain")
