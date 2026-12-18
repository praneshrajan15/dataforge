"""Maintained SQL and Python alternative. Resolve source access by exhaustive allocation."""
import json
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

sys.path.insert(0,str(Path(__file__).parent))
import rival
from incumbent import _allocations, _test
from maintained import map_sources, resolve, compiler, coverage, joins, report, separator
from reporting_engine.ports import digest


def universe(x,memory):
    grids,fields,bridges=map_sources(x)
    rule,use=resolve(dict(x,cases=grids[2]),memory,compiler)
    parents={p:{p} for p,_,_ in grids[1]}
    if coverage(x)=="closed":
        paths=list(joins(bridges,parents,[],{row[0] for row in grids[0]}))
    else:
        paths=[([[p,u] for p,t,_ in grids[1] for u,_,a,_,_ in grids[0] if a>t],[])]
    facts={}
    for edges,_ in paths:
        data=dict(units=grids[0],parents=grids[1],edges=edges,end=x["end"])
        for pairs,gaps in _allocations(data):
            for mask in rule["masks"]:
                facts[mask,pairs]=report(data,mask,rule["grain"],gaps,x["prior"])
    return facts,grids[0],dict(fields=fields,routes=[path for _,path in paths],rule=rule,
                               learning=use,distinction=separator(rule["masks"]))


def columns(x,worlds,units,rule):
    for d in x["menu"]:
        if d["purpose"]=="report" and d["delay"]<d["until"] and max(d["cost"],d["delay"])<=2:
            yield d,["yes" if _test(p,d["test"]) else "no" for _,p in worlds]
    for key,d in x["directory"].items():
        if (d["state"]!="current" or d["origin"] is not None or not d["complete"]
                or d["basis"]!=x["source"] or not d["issued"]<=x["asof"]<d["expires"]-2):
            continue
        labels=sorted(d["headers"])
        if (d["issuer"]==x["registrar"] and d["policy"] is None
                and labels==["folio","previous","reference","serial"] and d["where"][0]=="venue"):
            target={unit[0] for unit in units if unit[1] in d["where"][1]}
            series=[frozenset(pair for pair in pairs if pair[1] in target) for _,pairs in worlds]
        elif (d["issuer"]==x["registrar"] and d["policy"] is None
                and labels in (["previous","serial"],["origin","ticket"])):
            axis,first,last=d["where"]
            focus={u for u,_,t,_,_ in units if first<=t<=last}
            if not focus or axis!="began":
                continue
            series=[tuple((p,u) for p,u in pairs if u in focus) for _,pairs in worlds]
        elif (d["policy"] in rule["citations"] and d["issuer"] in x["powers"][x["recipient"]]
              and labels in (["admit","closing","entry"],["counted","opened","present"])):
            if not any(p["id"]==d["policy"] and p["issuer"]==d["issuer"] and
                       p["at"]<=d["issued"] and p["text"].endswith(" where decided by opening and presence.")
                       for p in x["papers"]):
                continue
            axis,flag=d["where"]
            offsets=[n*66 for n in range(4) if (n//2 if axis=="opened" else n%2)==flag]
            series=[tuple(int(m,16)>>i&1 for i in offsets) for m,_ in worlds]
        else:
            continue
        yield dict(id=key,delay=1,cost=1,until=3,uncertain=d["optional"]),series


def prefer(x,worlds,units,rule,actual):
    bank=sorted(columns(x,worlds,units,rule),key=lambda pair:pair[0]["id"])
    ids=[d["id"] for d,_ in bank]
    outcomes=defaultdict(set)
    fixed={}
    for n,((_,p),r) in enumerate(worlds.items()):
        fixed.setdefault(p,set(r.items())).intersection_update(r.items())
        for case in product(*[(v[n],"unknown") if d.get("uncertain") else (v[n],) for d,v in bank]):
            outcomes[case].add(n)
    rows=[set(r.items()) for r in worlds.values()]

    def certain(group):
        return set.intersection(*(rows[j] for j in set.union(*(outcomes[v] for v in group))))

    needed={}
    def preserve(group,answers):
        old=rival.choose(dict(x,answers=answers),fixed)
        if old is None:
            needed.update(dict.fromkeys(group,certain(group)))
            return
        i=ids.index(old)
        for a in {v[i] for v in group}:
            preserve([v for v in group if v[i]==a],{**answers,old:a})

    preserve(list(outcomes),{})
    # Compare every possible first read and every affordable response to each outcome.
    def select(group,used,clock,spent):
        exact=certain(group)
        records=[]
        if all(needed[v]<=exact for v in group):
            rank=(sum(k.startswith("prior") for k,_ in exact),len(exact),-spent,-len(used))
            records.append(([rank]*len(group),dict.fromkeys(group,used)))
        for i,(d,_) in enumerate(bank):
            end=clock+d["delay"]
            cash=spent+d["cost"]
            if d["id"] in used or cash>2 or end>2 or end>=d["until"]:
                continue
            sub=defaultdict(list)
            for v in group:
                sub[v[i]].append(v)
            records_in_branch=[select(g,used+(d["id"],),end,cash) for g in sub.values()]
            if all(records_in_branch):
                records.append((sorted(s for rank,_ in records_in_branch for s in rank),
                                {k:v for _,routes in records_in_branch for k,v in routes.items()}))
        def rank_choices(record):
            return [sorted(v[j] for v in record[0]) for j in range(4)]
        return max(records,key=rank_choices,default=None)

    routes=select(list(outcomes),(),0,0)[1]
    prefix=dict(x["answers"])
    n=list(worlds).index(actual)
    for k,row in x["acquired"].items():
        prefix[k]="unknown" if row["status"]=="unavailable" else bank[ids.index(k)][1][n]
    suffix,={route[len(prefix):][:1] for case,route in routes.items()
             if all(case[ids.index(k)]==a for k,a in prefix.items())}
    return suffix[0] if suffix else None


def solve(x,memory):
    if not x.get("directory"):
        return rival.solve(x,memory)
    initial=dict(x,papers=[d for d in x["papers"] if not d["id"].startswith("book_")])
    original,units,proof=universe(initial,memory)
    all_rows,_,result=universe(x,memory)
    tests={o["id"]:o["test"] for o in x["menu"]}
    values=defaultdict(set)
    states=[]
    for (mask,pairs),r in all_rows.items():
        if any(_test(pairs,tests[k])!=(v=="yes") for k,v in x["answers"].items() if v!="unknown"):
            continue
        if any({u:p for p,u in pairs}.get(k)!=v for k,v in x["bindings"].items()):
            continue
        states.append((mask,pairs))
        for k,v in r.items():
            values[k].add(v)
    if not states:
        return {"hold":"conflicting archives"}
    move=prefer(x,original,units,proof["rule"],states[0])
    if move:
        return dict(ask=move)
    reasons=[]
    if len(result["rule"]["masks"])>1:
        reasons.append("policy choice")
    if len({p for _,p in states})>1:
        reasons.append("missing transfer evidence")
    if tests.keys()-x["answers"].keys() and any(len(v)>1 for v in values.values()):
        reasons.append("budget exhausted" if not x["budget"] else "no guaranteed timely gain")
    return dict(result,worlds=states,claims={k:sorted(v) for k,v in values.items()},
                evidence=digest(x),unresolved=reasons)


if __name__=="__main__":
    packet=json.load(sys.stdin)
    print(json.dumps(solve(packet["input"],packet["memory"])))
