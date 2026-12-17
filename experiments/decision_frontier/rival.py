"""Enumerate full plans with the maintained allocator and SQL rule evaluator."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

sys.path.insert(0,str(Path(__file__).parent))
from incumbent import _allocations, _recommend, _test
from maintained import compiler, coverage, joins, map_sources, propose, report, resolve
from reporting_engine.ports import digest


def allocations(x,memory):
    grids,_,bridges=map_sources(x)
    rule,_=resolve(dict(x,cases=grids[2]),memory,compiler)
    if coverage(x)=="closed":
        network=joins(bridges,{p:{p} for p,_,_ in grids[1]},[],{u[0] for u in grids[0]})
    else:
        network=[([[p,u] for p,last,_ in grids[1] for u,_,a,_,_ in grids[0] if last<a],[])]
    certain={}
    for edges,_ in network:
        data=dict(units=grids[0],parents=grids[1],end=x["end"],edges=edges)
        for pairs,gaps in _allocations(data):
            for mask in rule["masks"]:
                values=report(data,mask,rule["grain"],gaps,x["prior"])
                certain.setdefault(pairs,set(values.items())).intersection_update(values.items())
    return certain


def choose(x,fixed):
    offers=sorted((o for o in x["menu"] if o["purpose"]=="report" and
                   o["delay"]<=2 and o["delay"]<o["until"] and o["cost"]<=2),key=lambda o:o["id"])
    bank=defaultdict(set)
    for p in fixed:
        possible=[]
        for o in offers:
            reply="yes" if _test(p,o["test"]) else "no"
            possible.append([reply,"unknown"] if o.get("uncertain") else [reply])
        for key in product(*possible):
            bank[key].add(p)

    def facts(vectors):
        pairs=set.union(*(bank[v] for v in vectors))
        return pairs,set.intersection(*(fixed[p] for p in pairs))

    def enumerate_tables(vectors,path,at,cost):
        pairs,common=facts(vectors)
        score=sum(k.startswith("prior") for k,_ in common)
        yield {v:(common,score,cost,path) for v in vectors}
        for i,o in enumerate(offers):
            finish,paid=at+o["delay"],cost+o["cost"]
            if o["id"] in path or finish>=o["until"] or finish>2 or paid>2:
                continue
            groups=defaultdict(list)
            for v in vectors:
                groups[v[i]].append(v)
            for combination in product(*(enumerate_tables(block,path+(o["id"],),finish,paid)
                                         for block in groups.values())):
                yield {s:r for child in combination for s,r in child.items()}

    bounds={}
    for v in bank:
        cohort=list(bank)
        state=dict(x,menu=offers,now=0,budget=2,answers={})
        while True:
            pairs,known=facts(cohort)
            ask=_recommend(state,{p:fixed[p] for p in pairs})
            if not ask:
                bounds[v]=known
                break
            index=next(i for i,o in enumerate(offers) if o["id"]==ask)
            state["answers"][ask]=v[index]
            state["now"]+=offers[index]["delay"]
            state["budget"]-=offers[index]["cost"]
            cohort=[r for r in cohort if r[index]==v[index]]
    candidates=list(enumerate_tables(list(bank),(),0,0))
    upper={v:max(t[v][1] for t in candidates) for v in bank}
    allowed=[t for t in candidates if all(bounds[v]<=t[v][0] for v in bank)]

    def penalty(t):
        return (sorted((upper[v]-out[1] for v,out in t.items()),reverse=True),
                sorted(((out[2],len(out[3])) for out in t.values()),reverse=True))

    table=min(allowed,key=penalty)
    seen=x["answers"]
    options={r[3][len(seen):][:1] for v,r in table.items()
             if all(seen.get(o["id"],v[i])==v[i] for i,o in enumerate(offers))}
    path,=options
    return path[0] if path else None


def solve(x,memory):
    if x.get("objective")!="protected-v1":
        return propose(x,memory)
    action=choose(x,allocations(x,memory))
    if action:
        return {"ask":action}
    # Reuse the original proof assembler after the new scheduler elects to stop.
    proof=propose(dict(x,budget=0),memory)
    proof["evidence"]=digest(x)
    if x["budget"] and "budget exhausted" in proof["unresolved"]:
        proof["unresolved"][-1]="no guaranteed timely gain"
    return proof


if __name__=="__main__":
    data=json.load(sys.stdin)
    print(json.dumps(solve(data["input"],data["memory"])))
