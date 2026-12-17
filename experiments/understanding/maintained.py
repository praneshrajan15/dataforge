"""Offline SQL adapter for the maintained independent continuity comparator."""
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0,str(Path(__file__).parent))
from incumbent import _allocations, _recommend, _test
from reporting_engine.ports import digest
from reporting_engine.understanding.evidence import coverage
from reporting_engine.understanding.language import DOMAIN, resolve, separator


def compiler(clause):
    words=clause.replace("("," ( ").replace(")"," ) ").split()
    expression=[]
    for word in words:
        if word in {"opened","present","ordinary","and","or","not","(",")"}:
            expression.append(word.upper())
        elif re.fullmatch("resumed([0-9]|[12][0-9]|3[01])",word):
            expression.append(f"(gap <= {int(word[7:])})")
        else:
            raise ValueError(word)
    if len(words)>64:
        raise ValueError("limit")
    with sqlite3.connect(":memory:") as db:
        db.execute("create table states(opened int,present int,ordinary int,gap int)")
        db.executemany("insert into states values(?,?,?,?)",DOMAIN)
        return hex(sum(1<<(i-1) for i, in db.execute(
            "select rowid from states where "+" ".join(expression))))


def map_sources(x):
    names=["ticket branch admitted ended flag","origin last disposal","opened present counted"]
    aliases=dict(zip("serial venue began through review sender departed outcome".split(),
                     (names[0]+" "+names[1]).split(),strict=True))
    selected,grids,bridges={},{},{}
    for key,(head,*rows) in x["tables"].items():
        if len(head)==2:
            bridges[key]=rows
            continue
        lookup={aliases.get(h.lower(),h.lower()):h for h in head}
        i,=[i for i,s in enumerate(names) if set(s.split())==lookup.keys()]
        columns=[lookup[h] for h in names[i].split()]
        selected[str(i)]=[key,columns]
        grids[i]=[[r[head.index(c)] for c in columns] for r in rows]
    return grids,selected,bridges


def joins(network,reach,route,targets):
    if not network and reach.keys()<=targets:
        yield [[p,u] for u in reach for p in reach[u]],route
    for name,rows in network.items():
        for side in (0,1):
            if not all(row[side] in reach for row in rows):
                continue
            step=defaultdict(set)
            for row in rows:
                step[row[1-side]].update(reach[row[side]])
            if step or not reach:
                yield from joins({k:v for k,v in network.items() if k!=name},step,
                                 route+[[name,side]],targets)


def report(data,mask,grain,gaps,prior):
    row={}
    keys=defaultdict(set)
    for u,s,a,b,f in data["units"]:
        offset=int(0<a<=data["end"])*4+int(a<=data["end"]<=b)*2+int(f==0)
        include=bool(int(mask,16)&2**(offset*33+min(gaps.get(u,32),32)))
        row["member"+u]=int(include)
        keys[s].update([s if grain=="sites" else u] if include else [])
    row.update({"site"+s:len(k) for s,k in keys.items()})
    row["total"]=sum(map(len,keys.values()))
    for name,metric,n,was in prior:
        row["prior"+name]=int(was!=(row[metric]>=n))
    return row


def propose(x,memory):
    grids,fields,bridges=map_sources(x)
    rule,use=resolve(dict(x,cases=grids[2]),memory,compiler)
    if "hold" in rule:
        return rule
    sources={p:{p} for p,_,_ in grids[1]}
    if coverage(x)=="closed":
        paths=list(joins(bridges,sources,[],{u[0] for u in grids[0]}))
    elif coverage(x) in ("fragment","filtered"):
        paths=[([[p,u] for p,t,_ in grids[1] for u,_,a,_,_ in grids[0] if a>t],[])]
    else:
        return {"hold":"missing population"}
    worlds,compatible,fixed={},defaultdict(set),{}
    checks={m["id"]:m["test"] for m in x["menu"]}
    for edges,route in paths:
        data=dict(units=grids[0],parents=grids[1],end=x["end"],edges=edges)
        for pairs,gaps in _allocations(data):
            if any(v!="unknown" and _test(pairs,checks[k])!=(v=="yes") for k,v in x["answers"].items()):
                continue
            for mask in rule["masks"]:
                worlds[(mask,pairs)]=[mask,pairs]
                r=report(data,mask,rule["grain"],gaps,x["prior"])
                fixed.setdefault(pairs,set(r.items())).intersection_update(r.items())
                for k,v in r.items():
                    compatible[k].add(v)
    if not fixed:
        return {"hold":"conflict"}
    request=_recommend(x,fixed)
    if request:
        return {"ask":request}
    reasons=[]
    if len(rule["masks"])>1:
        reasons.append("policy choice")
    if len(fixed)>1:
        reasons.append("missing transfer evidence")
    if checks.keys()-x["answers"].keys() and any(len(v)>1 for v in compatible.values()):
        reasons.append("budget exhausted" if not x["budget"] else "no guaranteed timely gain")
    return dict(rule=rule,worlds=list(worlds.values()),claims={k:sorted(v) for k,v in compatible.items()},
                learning=use,fields=fields,routes=[p for _,p in paths],distinction=separator(rule["masks"]),
                unresolved=reasons,evidence=digest(x))


if __name__=="__main__":
    packet=json.load(sys.stdin)
    try:
        print(json.dumps(propose(packet["input"],packet["memory"])))
    except (KeyError,ValueError,IndexError,TypeError,sqlite3.Error):
        print(json.dumps({"hold":"unsupported materials"}))
