"""Discover informative register partitions and plan reads against all compatible replies."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from functools import lru_cache
from itertools import product
from typing import Any

from ..ports import require
from .investigation import plan


def partitions(
    x: dict[str, Any], units: list[Any], rule: dict[str, Any]
) -> Iterator[tuple[str, tuple[str, list[Any]]]]:
    """Identify the observable partition each candidate could disclose."""
    for name, d in x["directory"].items():
        if (
            d["origin"] is not None
            or not d["complete"]
            or d["state"] != "current"
            or d["basis"] != x["source"]
            or d["issued"] > x["asof"]
            or d["expires"] <= x["asof"] + 2
        ):
            continue
        fields = set(d["headers"])
        where = d["where"]
        if (
            d["issuer"] == x["registrar"]
            and d["policy"] is None
            and where[0] == "venue"
            and fields == {"serial", "reference", "folio", "previous"}
        ):
            keys = sorted(u for u, s, *_ in units if s in where[1])
            if keys:
                yield name, ("links", keys)
        if (
            d["issuer"] == x["registrar"]
            and d["policy"] is None
            and fields in ({"serial", "previous"}, {"ticket", "origin"})
            and where[0] == "began"
        ):
            keys = sorted(u for u, _, t, _, _ in units if where[1] <= t <= where[2])
            if keys:
                yield name, ("links", keys)
        if (
            d["issuer"] in x["powers"][x["recipient"]]
            and d["policy"] in rule["citations"]
            and fields in ({"opened", "present", "counted"}, {"entry", "closing", "admit"})
        ):
            (policy,) = [p for p in x["papers"] if p["id"] == d["policy"]]
            if (
                policy["issuer"] == d["issuer"]
                and policy["at"] <= d["issued"]
                and policy["text"].endswith(" where decided by opening and presence.")
            ):
                yield (
                    name,
                    (
                        "cases",
                        [
                            132 * a + 66 * b
                            for a, b in product(range(2), repeat=2)
                            if (a if where[0] == "opened" else b) == where[1]
                        ],
                    ),
                )


Vector = tuple[Any, ...]
Plan = tuple[list[tuple[int, int, int, int]], dict[str, Any]]


def choose(
    x: dict[str, Any], pool: list[Any], units: list[Any], rule: dict[str, Any], current: list[Any]
) -> str | None:
    """Preserve every key the older protected planner can settle on the same response."""
    books = dict(partitions(x, units, rule))
    options = {
        o["id"]: o
        for o in x["menu"]
        if o["purpose"] == "report"
        and o["delay"] <= 2
        and o["cost"] <= 2
        and o["delay"] < o["until"]
    }
    options.update(
        {
            k: {"cost": 1, "delay": 1, "until": 3, "uncertain": x["directory"][k]["optional"]}
            for k in books
        }
    )
    names = sorted(options)

    def prediction(state: Sequence[Any], name: str) -> str | tuple[Any, ...]:
        (mask, links), _, answers = state
        if name not in books:
            return "yes" if answers[name] else "no"
        kind, cols = books[name]
        if kind == "links":
            lookup = {u: p for p, u in links}
            return tuple(lookup.get(u) for u in cols)
        return tuple((int(mask, 16) >> bit) & 1 for bit in cols)

    vectors: dict[Vector, set[int]] = {}
    for n, state in enumerate(pool):
        choices = []
        for k in names:
            possible = [prediction(state, k)]
            if options[k].get("uncertain"):
                possible.append("unknown")
            choices.append(possible)
        for v in product(*choices):
            vectors.setdefault(v, set()).add(n)
    require(len(vectors) <= 4096, "archive search limit")

    @lru_cache(None)
    def known(indices: frozenset[int]) -> frozenset[str]:
        return frozenset(
            k for k, _ in set.intersection(*(set(pool[i][1].items()) for i in indices))
        )

    def facts(group: Collection[Vector]) -> frozenset[str]:
        return known(frozenset().union(*(vectors[v] for v in group)))

    def split(group: Collection[Vector], k: str) -> dict[Any, list[Vector]]:
        branches: dict[Any, list[Vector]] = {}
        pos = names.index(k)
        for v in group:
            branches.setdefault(v[pos], []).append(v)
        return branches

    protected = {}

    def protect(group: Collection[Vector], tree: dict[str, Any]) -> None:
        if not tree:
            certain = facts(group)
            protected.update(dict.fromkeys(group, certain))
            return
        for val, branch in split(group, tree["ask"]).items():
            protect(branch, tree["branches"][val])

    protect(vectors, plan(x, pool)["tree"])

    def visit(group: Collection[Vector], seen: set[str], at: int, cost: int) -> Plan | None:
        exact = facts(group)
        candidates: list[Plan] = []
        if all(protected[v] <= exact for v in group):
            d = sum(k.startswith("prior") for k in exact)
            candidates.append(([(d, len(exact), -cost, -len(seen))] * len(group), {}))
        for k in names:
            o = options[k]
            arrival = at + o["delay"]
            paid = cost + o["cost"]
            if k in seen or paid > 2 or arrival > 2 or arrival >= o["until"]:
                continue
            parts = split(group, k)
            if len(parts) == 1:
                continue
            scores, children = [], {}
            for answer, sub in parts.items():
                node = visit(sub, seen | {k}, arrival, paid)
                if node is None:
                    break
                rank, children[answer] = node
                scores.extend(rank)
            else:
                candidates.append((sorted(scores), {"name": k, "branches": children}))
        # Compare all guaranteed outcomes before considering expense on any one branch.
        return max(
            candidates,
            key=lambda c: tuple(sorted(col) for col in zip(*c[0], strict=True)),
            default=None,
        )

    solution = visit(vectors, set(), 0, 0)
    if solution is None:
        raise ValueError("no admissible plan")
    _, tree = solution
    received = dict(x["answers"])
    for k, b in x["acquired"].items():
        received[k] = "unknown" if b["status"] == "unavailable" else prediction(current, k)
    while received:
        tree = tree["branches"][received.pop(tree["name"])]
    answer_id: str | None = tree.get("name")
    return answer_id
