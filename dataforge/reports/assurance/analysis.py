"""Reason about mutually exclusive identity mappings with exact integer arithmetic."""

from __future__ import annotations

from itertools import product
from typing import Any

import z3  # type: ignore[import-untyped]

from ..autonomous.catalog import require

Json = dict[str, Any]
Grid = list[list[Any]]
Amounts = dict[str, int]


def assess(
    grant: Json, event: Json, components: Grid, routing: dict[str, list[str]]
) -> tuple[Json, Json]:
    """Deduce invariants and provide a distinguishing allocation for each unresolved answer."""
    names = grant["successors"]
    require(len(names) == len(set(names)) == 2, "two authorized successors")
    require(
        event["from"] == grant["parent"] and event["as_of"] == grant["effective"],
        "effective identity",
    )
    require(event["definition"] == grant["definition"], "owner confirmation for a new definition")
    require(len(components) in range(1, 9), "bounded components")
    amounts = {}
    for key, raw, credit, used, edit in components:
        require(
            key not in amounts
            and key
            and all(type(x) is int and 0 <= x <= 99999 for x in [raw, credit, used, edit])
            and used <= 1,
            "typed unique component",
        )
        amounts[key] = raw + (1 - used) * credit + edit
    require(set(amounts) == set(routing), "full component mapping")
    options = []
    for key in amounts:
        candidates = routing[key]
        require(
            candidates
            and set(candidates) <= set(names)
            and len(set(candidates)) == len(candidates),
            "consistent successor options",
        )
        options.append(candidates)
    group = [list(amounts).index(k) for k in event.get("together", [])]
    worlds = []
    for placement in product(*options):
        if len({placement[i] for i in group}) > 1:
            continue
        allocation = {
            n: sum(
                value for who, value in zip(placement, amounts.values(), strict=True) if who == n
            )
            for n in names
        }
        if all(lo <= allocation[n] <= hi for n, (lo, hi) in event["bounds"].items()):
            worlds.append((placement, allocation))
    require(worlds, "contradictory evidence")
    total = sum(amounts.values())
    lower = {n: min(a[n] for _, a in worlds) for n in names}
    upper = {n: max(a[n] for _, a in worlds) for n in names}
    result: Json = {
        "total": total,
        "bounds": {n: [lower[n], upper[n]] for n in names},
        "exact": {n: lower[n] for n in names if lower[n] == upper[n]},
    }
    impact = {}
    for decision in event["prior"]:
        who, level = decision["entity"], decision["threshold"]
        require(
            decision["edition"] == grant["prior"]
            and who in names
            and type(decision["outcome"]) is bool,
            "original decision evidence",
        )
        response = "uncertain"
        if lower[who] >= level or upper[who] < level:
            response = "unchanged" if (lower[who] >= level) == decision["outcome"] else "changed"
        require(decision["id"] not in impact, "distinct decision identity")
        impact[decision["id"]] = response
    # Independent symbolic encoding challenges both endpoints of each interval.
    choices = [z3.Bool(f"place{i}") for i in range(len(options))]
    solver = z3.Solver()
    solver.set(timeout=1500)
    for selected, candidates in zip(choices, options, strict=True):
        if len(candidates) == 1:
            solver.add(selected == (candidates[0] == names[0]))
    for j in group[1:]:
        solver.add(choices[j] == choices[group[0]])
    sums = {
        names[0]: z3.Sum([z3.If(c, v, 0) for c, v in zip(choices, amounts.values(), strict=True)])
    }
    sums[names[1]] = total - sums[names[0]]
    for name, (lo, hi) in event["bounds"].items():
        solver.add(sums[name] >= lo, sums[name] <= hi)
    require(solver.check() == z3.sat, "nonempty proof domain")
    for name, x in sums.items():
        require(
            solver.check(x == lower[name]) == z3.sat
            and solver.check(x == upper[name]) == z3.sat
            and solver.check(z3.Or(x < lower[name], x > upper[name])) == z3.unsat,
            "tight verified bounds",
        )
    for d in event["prior"]:
        x = sums[d["entity"]] >= d["threshold"]
        answer = impact[d["id"]]
        if answer == "uncertain":
            require(
                solver.check(x) == z3.sat and solver.check(z3.Not(x)) == z3.sat, "two decisions"
            )
        else:
            require(
                solver.check(x != (d["outcome"] == (answer == "unchanged"))) == z3.unsat,
                "invariant decision",
            )
    result["impact"] = impact
    fact = []
    alternatives = []
    if len(result["exact"]) != len(names):
        # Smallest set of keys whose assignment determines every requested exact result.
        from itertools import combinations

        for width in range(1, len(amounts) + 1):
            for subset in combinations(range(len(amounts)), width):
                grouped: dict[tuple[str, ...], Amounts] = {}
                for placement, values in worlds:
                    projection = tuple(placement[i] for i in subset)
                    if grouped.setdefault(projection, values) != values:
                        break
                else:
                    fact = [list(amounts)[i] for i in subset]
                    break
            if fact:
                break
        alternatives = [
            min((a for _, a in worlds), key=lambda a: a[names[0]]),
            max((a for _, a in worlds), key=lambda a: a[names[0]]),
        ]
    return result, {"need": fact, "alternatives": alternatives, "admissible": len(worlds)}
