"""Optional evidence allocation with a per-reply preservation constraint."""

from __future__ import annotations

from functools import lru_cache
from itertools import product
from typing import Any

from ..continuity import _strategy
from ..ports import require

History = tuple[tuple[int, str], ...]
Vectors = tuple[tuple[str, ...], ...]
Plan = tuple[tuple[list[int], list[tuple[int, int]]], dict[str, Any]]


def plan(x: dict[str, Any], states: list[Any]) -> dict[str, Any]:
    """Optimize a two-tick decision tree from the original, unfiltered evidence.

    A plan must preserve each fact the ordinary policy settles in every reachable
    reply pattern. Rank by the sorted shortfalls versus the best legal path in
    each pattern, then by sorted evidence costs. No probability model.
    """
    require(
        x.get("objective") == "protected-v1"
        and x["decision_due"] == 2
        and x["due"] >= 2
        and x["horizon"] >= 2
        and len(x["menu"]) <= 6,
        "unsupported scope",
    )
    menu = sorted(
        (
            o
            for o in x["menu"]
            if o["purpose"] == "report"
            and o["cost"] <= 2
            and o["delay"] <= 2
            and o["delay"] < o["until"]
        ),
        key=lambda o: o["id"],
    )
    require(
        all(
            type(o["delay"]) is int
            and o["delay"] >= 1
            and type(o["cost"]) is int
            and o["cost"] >= 1
            for o in menu
        ),
        "invalid cost",
    )
    ids = [o["id"] for o in menu]
    require(len(ids) == len(set(ids)), "ambiguous evidence")
    signatures: set[tuple[str, ...]] = set()
    for _, _, tests in states:
        values = [
            ["yes" if tests[o["id"]] else "no"] + (["unknown"] if o.get("uncertain") else [])
            for o in menu
        ]
        signatures.update(product(*values))
    root = tuple(sorted(signatures))
    require(0 < len(root) <= 729, "outside reply bound")

    @lru_cache(None)
    def facts(history: History) -> list[Any]:
        return [
            s
            for s in states
            if all(a == "unknown" or s[2][ids[i]] == (a == "yes") for i, a in history)
        ]

    @lru_cache(None)
    def known(history: History) -> frozenset[str]:
        rows = facts(history)
        first = rows[0][1]
        return frozenset(k for k in first if all(r[k] == first[k] for _, r, _ in rows))

    def options(history: History) -> list[int]:
        at = sum(menu[i]["delay"] for i, _ in history)
        left = 2 - sum(menu[i]["cost"] for i, _ in history)
        return [
            i
            for i, o in enumerate(menu)
            if i not in dict(history)
            and o["cost"] <= left
            and at + o["delay"] <= 2
            and at + o["delay"] < o["until"]
        ]

    def urgent(keys: frozenset[str]) -> int:
        return sum(k.startswith("prior") for k in keys)

    protected = {}

    def baseline(history: History, vectors: Vectors) -> None:
        action = _strategy(
            x,
            facts(history),
            [menu[i] for i in options(history)],
            sum(menu[i]["delay"] for i, _ in history),
            2 - sum(menu[i]["cost"] for i, _ in history),
        )[1]
        if action is None:
            for v in vectors:
                protected[v] = known(history)
            return
        i = ids.index(action)
        for reply in sorted({v[i] for v in vectors}):
            baseline(history + ((i, reply),), tuple(v for v in vectors if v[i] == reply))

    baseline((), root)

    # Compute ceilings from the test matrix alone. Do not consult actual replies.
    def ceiling(v: tuple[str, ...], history: History = ()) -> int:
        return max(
            [urgent(known(history))]
            + [ceiling(v, history + ((i, v[i]),)) for i in options(history)]
        )

    upper = {v: ceiling(v) for v in root}

    def best(history: History, vectors: Vectors) -> Plan | None:
        candidates: list[Plan] = []
        available = known(history)
        if all(protected[v] <= available for v in vectors):
            cost = sum(menu[i]["cost"] for i, _ in history)
            loss = sorted((upper[v] - urgent(available) for v in vectors), reverse=True)
            candidates.append(((loss, [(cost, len(history))] * len(vectors)), {}))
        # Combining disjoint branches preserves the ordering of sorted loss vectors.
        for i in options(history):
            branches, losses, costs = {}, [], []
            for reply in sorted({v[i] for v in vectors}):
                child = best(history + ((i, reply),), tuple(v for v in vectors if v[i] == reply))
                if child is None:
                    break
                (loss, expense), branches[reply] = child
                losses.extend(loss)
                costs.extend(expense)
            else:
                rank = sorted(losses, reverse=True), sorted(costs, reverse=True)
                candidates.append((rank, {"ask": ids[i], "branches": branches}))
        return min(candidates, key=lambda c: c[0], default=None)

    solution = best((), root)
    if solution is None:
        raise ValueError("no admissible plan")
    rank, tree = solution
    return {
        "tree": tree,
        "patterns": len(root),
        "max_shortfall": rank[0][0],
        "max_cost": rank[1][0][0],
    }


def next_read(x: dict[str, Any], result: dict[str, Any]) -> str | None:
    """Follow only the committed prefix, even after JSON key reordering."""
    answers = x["answers"].copy()
    menu = {o["id"]: o for o in x["menu"]}
    node = result["tree"]
    at, left = 0, 2
    while answers:
        key = node["ask"]
        reply = answers.pop(key)
        node = node["branches"][reply]
        at += menu[key]["delay"]
        left -= menu[key]["cost"]
    require((at, left) == (x["now"], x["budget"]), "stale investigation")
    answer: str | None = node.get("ask")
    return answer
