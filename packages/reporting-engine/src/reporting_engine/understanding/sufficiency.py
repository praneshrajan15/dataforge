"""Read-only analysis of which missing records could settle prior assessments."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import combinations, product
from typing import Any

from ..ports import require


def distinguish(
    worlds: list[Any], rows: list[dict[str, Any]], metrics: list[str], offers: list[dict[str, Any]]
) -> dict[str, Any]:
    """Minimize the number of complete successor records or binding rulings needed.

    A record includes an explicit no-successor result when applicable. This is a
    request specification only. It never creates a fact or authorizes a read.
    """
    ordered_metrics = tuple(sorted(metrics))
    require(worlds and len(rows) == len(worlds), "missing possibilities")
    outcomes = [tuple(row[k] for k in ordered_metrics) for row in rows]
    links = [dict(pairs) for _, pairs in worlds]
    sources = sorted(set().union(*(m.keys() for m in links)))
    questions = []
    vectors = []
    for source in sources:
        vector = tuple(m.get(source) for m in links)
        if len(set(vector)) > 1:
            questions.append({"successorOf": source})
            vectors.append(vector)
    if len({mask for mask, _ in worlds}) > 1:
        for a, b in product((0, 1), repeat=2):
            vector = tuple((int(mask, 16) >> (132 * a + 66 * b)) & 1 for mask, _ in worlds)
            if len(set(vector)) > 1:
                questions.append({"opened": a, "present": b})
                vectors.append(vector)
    require(len(questions) <= 7, "outside record bound")

    def disagreement(columns: list[Any]) -> list[int]:
        first: dict[tuple[Any, ...], int] = {}
        for i, outcome in enumerate(outcomes):
            key = tuple(col[i] for col in columns)
            j = first.setdefault(key, i)
            if outcome != outcomes[j]:
                return [j, i]
        return []

    # Even perfect replies to every listed report test can be insufficient.
    existing = []
    for o in offers:
        if o["purpose"] == "report":
            p, u = o["test"]
            existing.append(tuple(p in m and (u == "*" or m[p] == u) for m in links))
    for n in range(len(questions) + 1):
        for subset in combinations(range(len(questions)), n):
            if not disagreement([vectors[i] for i in subset]):
                return {
                    "metrics": ordered_metrics,
                    "proposed": [questions[i] for i in subset],
                    "indistinguishable": disagreement(existing),
                }
    raise ValueError("no sufficient observation basis")


def questions(
    worlds: list[Any],
    rows: list[dict[str, Any]],
    metrics: list[str],
    units: list[Any],
    parents: list[Any],
) -> dict[str, Any]:
    """Suggest up to two supplementary yes/no questions. Never a broker request.

    Optimize for specific unresolved keys determined for every possible answer,
    then the minimum number settled in any answer branch, then fewer questions.
    """
    targets = sorted(metrics)
    if not targets:
        return {}
    ends = {p: t for p, t, _ in parents}
    starts = {u: t for u, _, t, _, _ in units}
    age = [{u: starts[u] - ends[p] - 1 for p, u in links} for _, links in worlds]
    tests: dict[tuple[int, ...], dict[str, Any]] = {}

    def add(question: dict[str, Any], bits: Iterable[int]) -> None:
        vector = tuple(bits)
        if len(set(vector)) > 1:
            tests.setdefault(vector, question)

    for u in sorted(starts):
        # Only actual gaps can change the truth of a cumulative interval test.
        for limit in sorted({a[u] for a in age if u in a and a[u] < 32}):
            add({"unit": u, "maximumBreak": limit}, (a.get(u, 32) <= limit for a in age))
    for a, b in product((0, 1), repeat=2):
        add({"opened": a, "present": b}, (int(m, 16) >> (132 * a + 66 * b) & 1 for m, _ in worlds))
    result = {}
    for budget in (1, 2):
        best = (0, 0, 0)
        answer = {"questions": [], "certain": [], "minimum": 0}
        for size in range(1, budget + 1):
            for vectors in combinations(tests, size):
                grouped: dict[tuple[int, ...], set[tuple[str, int]]] = {}
                for i, r in enumerate(rows):
                    values = {(k, r[k]) for k in targets}
                    group = tuple(v[i] for v in vectors)
                    grouped.setdefault(group, values.copy()).intersection_update(values)
                keys = [{k for k, _ in g} for g in grouped.values()]
                stable = sorted(set.intersection(*keys))
                minimum = min(map(len, keys))
                score = (len(stable), minimum, -size)
                if score > best:
                    best = score
                    answer = {
                        "questions": [tests[v] for v in vectors],
                        "certain": stable,
                        "minimum": minimum,
                    }
        result[str(budget)] = answer
    return result
