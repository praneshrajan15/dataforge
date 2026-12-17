"""Read-only analysis of which missing records could settle prior assessments."""
from __future__ import annotations

from itertools import combinations, product

from ..ports import require


def distinguish(worlds, rows, metrics, offers):
    """Minimize the number of complete successor records or binding rulings needed.

    A record includes an explicit no-successor result when applicable. This is a
    request specification only. It never creates a fact or authorizes a read.
    """
    metrics = tuple(sorted(metrics))
    require(worlds and len(rows)==len(worlds), "missing possibilities")
    outcomes = [tuple(row[k] for k in metrics) for row in rows]
    links = [dict(pairs) for _,pairs in worlds]
    sources = sorted(set().union(*(m.keys() for m in links)))
    questions = []
    vectors = []
    for source in sources:
        vector = tuple(m.get(source) for m in links)
        if len(set(vector))>1:
            questions.append(dict(successorOf=source))
            vectors.append(vector)
    if len({mask for mask,_ in worlds})>1:
        for a,b in product((0,1),repeat=2):
            vector = tuple((int(mask,16) >> (132*a+66*b)) & 1 for mask,_ in worlds)
            if len(set(vector))>1:
                questions.append(dict(opened=a,present=b))
                vectors.append(vector)
    require(len(questions)<=7,"outside record bound")

    def disagreement(columns):
        first = {}
        for i,outcome in enumerate(outcomes):
            key = tuple(col[i] for col in columns)
            j = first.setdefault(key,i)
            if outcome!=outcomes[j]:
                return [j,i]
        return []

    # Even perfect replies to every listed report test can be insufficient.
    existing = []
    for o in offers:
        if o["purpose"]=="report":
            p,u = o["test"]
            existing.append(tuple(p in m and (u=="*" or m[p]==u) for m in links))
    for n in range(len(questions)+1):
        for subset in combinations(range(len(questions)),n):
            if not disagreement([vectors[i] for i in subset]):
                return dict(metrics=metrics, proposed=[questions[i] for i in subset],
                            indistinguishable=disagreement(existing))
    raise ValueError("no sufficient observation basis")
