"""Bound the value of knowing future replies, while protecting each old conclusion."""
from collections import defaultdict
from itertools import product

from check import reduce_rows
from editions import library, location, TIMES
from evaluate import oracle
from judge import expected
from materials import records
from reference import _positive


def ceiling(control: dict, task: str, month: int, rev: int) -> int:
    """Maximize realized assessments over policies safe for every possible response."""
    rows,offers,_=expected(control,"Group",month,min(rev,7))
    legal,_,_,_,best=oracle(rows,offers)
    original=best[0]
    menu=[(o["cost"],o["delay"],o["until"],o.get("uncertain",False)) for o in legal]
    answers=location(control,month)[1]
    observed=tuple(answers[o["id"]] for o in legal)
    trace=control["history"][task]
    check=original[observed]
    assert check[3]==tuple(step[1]["ask"] for step in trace[0][:-1])
    assert (check[0]|check[1])=={k for k,v in trace[3]["body"]["claims"].items() if len(v)==1}

    books,bank=library(control,rev)
    selected=[]
    units=records(control["wave"],control["seed"],month,"fragment")[0]["units"]
    for author,d in books:
        if (d["month"]!=month or d["state"]!="current" or d["origin"] is not None
                or not d["complete"] or d["expires"]<=TIMES[rev-1]+2
                or author!=("Board" if month==5 else "Registrar")):
            continue
        field,*args=d["where"]
        if month==5:
            # The new finding resolves exactly one of the off-diagonal cases.
            bit=1 if (args[0] if field=="opened" else 1-args[0]) else 0
            column=[w[0]>>bit&1 for w,_ in rows]
        else:
            domain={u for u,s,a,_,_ in units if
                    (s in args[0] if field=="venue" else args[0]<=a<=args[1])}
            column=[frozenset((p,u) for p,u in w[1] if u in domain) for w,_ in rows]
        payload=bank[d["id"]]
        if payload is None:
            observed+=("unknown",)
        else:
            matches=reduce_rows(rows,control,rev,month,d,payload)
            value,={column[i] for i,r in enumerate(rows) if r in matches}
            assert [r for i,r in enumerate(rows) if column[i]==value]==matches
            observed+=(value,)
        menu.append((1,1,3,d["optional"]))
        selected.append(column)

    replies=defaultdict(set)
    for i,(w,_) in enumerate(rows):
        vector=["yes" if _positive(w,o["test"]) else "no" for o in legal]
        vector.extend(c[i] for c in selected)
        for v in product(*[(a,"unknown") if meta[-1] else (a,)
                           for a,meta in zip(vector,menu,strict=True)]):
            replies[v].add(i)
    assert observed in replies
    required={v:original[v[:len(legal)]][0]|original[v[:len(legal)]][1] for v in replies}
    named=[set(r.items()) for _,r in rows]

    def attainable(group,at,paid,used):
        possible=set.union(*(replies[v] for v in group))
        common={k for k,_ in set.intersection(*(named[i] for i in possible))}
        optimum=-1
        if all(required[v]<=common for v in group):
            optimum=sum(k.startswith("prior") for k in common) if observed in group else 0
        for i,(price,delay,until,_) in enumerate(menu):
            if i in used or paid+price>2 or at+delay>2 or at+delay>=until:
                continue
            parts=defaultdict(list)
            for v in group:
                parts[v[i]].append(v)
            scores=[attainable(block,at+delay,paid+price,used|{i}) for block in parts.values()]
            # All off-path continuations must exist. Only the observed branch earns credit.
            if min(scores)>=0:
                optimum=max(optimum,sum(scores))
        return optimum

    return attainable(list(replies),0,0,set())
