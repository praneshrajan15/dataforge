"""Detached signed replay, with proposed evidence contracts kept separate from receipts."""
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations, product
from pathlib import Path

from evaluate import execute, raw_snapshot
from forensics import ledgers, due, expected, exact
from materials import records
from reference import _positive
from replay import _read, validate
from reporting_engine.ports import digest, wire
from reporting_engine.understanding.discover import solve
from scoring import alternative_replies, score


def split(rows,test):
    return [[(w,r) for w,r in rows if _positive(w,test)==v] for v in (True,False)]


def greedy(ledger,task,party,month,rev):
    # Add a one-step useful test to the ordinary path when there is spare budget.
    replies=alternative_replies(ledger,month)
    rows,offers,_=expected(ledger,party,month,rev)
    prior=[m[1]["ask"] for m in ledger["history"][task][0][:-1]]
    cost=at=0
    while True:
        known=exact(rows)
        def benefit(rem):
            return sum(k.startswith("prior") for k in exact(rem)-known)
        if prior:
            pick=prior.pop(0)
        else:
            ranked=[]
            for o in offers:
                if (o["purpose"]!="report" or o.get("uncertain") or cost+o["cost"]>2 or
                        at+o["delay"]>=o["until"] or at+o["delay"]>2):
                    continue
                gains=[benefit(rem) for rem in split(rows,o["test"]) if rem]
                if max(gains)>0:
                    ranked.append((-min(gains),-max(gains),o["cost"],o["id"]))
            if not ranked:
                return sum(k.startswith("prior") for k in known),cost
            pick=min(ranked)[-1]
        offer,=[o for o in offers if o["id"]==pick]
        offers.remove(offer)
        cost+=offer["cost"]
        at+=offer["delay"]
        if replies[pick]!="unknown":
            rows=split(rows,offer["test"])[int(replies[pick]=="no")]


def projection(columns,values):
    # Each target must be a function of the selected observations.
    blocks=defaultdict(set)
    for i,r in enumerate(values):
        blocks[tuple(c[i] for c in columns)].add(r)
    counts=[{j for j,col in enumerate(zip(*block,strict=True)) if len(set(col))==1}
            for block in blocks.values()]
    return set.intersection(*counts),min(map(len,counts))


def coverage(ledger,task,party,month,rev,counter):
    x=dict(raw_snapshot(ledger,party,month,rev),objective="protected-v1")
    rows,offers,vault=expected(ledger,party,month,rev)
    path,_,missing=execute(solve,x,vault,trace=True)
    keys=missing["metrics"]
    if not keys:
        return
    # Rebuild using reference allocations, with no use of the worker's masks or counts.
    for name in path:
        o,=[o for o in offers if o["id"]==name]
        if vault[name]!="unknown":
            rows=[(w,r) for w,r in rows if _positive(w,o["test"])==(vault[name]=="yes")]
    data,_,_=records(ledger["wave"],ledger["seed"],month,ledger["condition"])
    parents={p:t for p,t,_ in data["parents"]}
    values=[tuple(r[k] for k in keys) for _,r in rows]
    existing=[tuple(_positive(w,o["test"]) for w,_ in rows) for o in offers if o["purpose"]=="report"]
    edges=set()
    intervals={}
    decisions={}
    for u,_,start,_,_ in data["units"]:
        for p in parents:
            edges.add(tuple([p,u] in w[1] for w,_ in rows))
        for gap in range(32):
            intervals[u,gap]=tuple(any(q==u and start<=parents[p]+gap+1 for p,q in w[1])
                                   for w,_ in rows)
    if rev==7:
        for pair,bit in [((0,1),1),((1,0),2)]:
            decisions[pair]=tuple(bool(w[0]&bit) for w,_ in rows)
    counter["open"]+=len(keys)
    counter["allListed"]+=len(projection(existing,values)[0])
    counter["tasks"]+=1
    for k in (1,2):
        for name,bank in [("edge",edges),("interval",intervals.values()),("finding",decisions.values()),
                          ("combined",[*intervals.values(),*decisions.values()])]:
            questions={col for col in bank if len(set(col))>1}
            rank=(0,0,0)
            for n in range(1,k+1):
                for cols in combinations(questions,n):
                    fixed,least=projection(cols,values)
                    rank=max(rank,(len(fixed),least,-n))
            counter[name+str(k)]+=rank[0]
            if name=="combined":
                offer=missing["supplementary"][str(k)]
                cols=[intervals[q["unit"],q["maximumBreak"]] if "unit" in q else
                      decisions[q["opened"],q["present"]] for q in offer["questions"]]
                fixed,least=projection(cols,values)
                assert offer["certain"]==sorted(keys[i] for i in fixed)
                assert (len(fixed),least,-len(cols))==rank and offer["minimum"]==least
                counter["questions"+str(k)]+=len(cols)
    if ledger["medium"]=="csv" and ledger["start"]=="supplied" and ledger["condition"]=="fragment":
        print("WITNESS",ledger["wave"],task,wire(missing).decode())


def detached(path,sha):
    draw,packets=_read(Path(path))
    assert draw[:2]==[sha,"trial"]
    totals=defaultdict(Counter)
    pending=set(product(("1","2"),("csv","sql"),("supplied","catalog"),("original","redrawn"),
                        ("ordinary","engine","rival")))
    owners=set()
    materials={}
    matched=defaultdict(dict)
    for (label,arm),bundle in sorted(packets.items()):
        w,m,s,d=re.fullmatch(r"compare \((\w+) (\w+) (\w+) (\w+)\)",label).groups()
        pending.remove((w,m,s,d,arm))
        ledger=validate(bundle)
        assert ledger["arm"]==arm and ledger["condition"]=="fragment"
        assert (ledger["wave"],ledger["medium"],ledger["start"],ledger["mode"])==(int(w),m,s,d)
        assert ledger["seed"]==int(digest([draw[2],w,m,s])[:16],16)
        owner=ledger["grant"]["body"]["owner"]
        assert owner not in owners
        owners.add(owner)
        counts=score(ledger)
        source=counts.pop("inputs")
        assert materials.setdefault(label,source)==source
        counts["installations"]=1
        if arm=="ordinary":
            observed=[greedy(ledger,*item) for item in due()]
            counts["greedyGain"]=sum(x for x,_ in observed)-counts["resolved"]
            counts["greedyCost"]=sum(y for _,y in observed)
        totals[d,arm].update(counts)
        totals["all",arm].update(counts)
        matched[label][arm]=ledger
    assert not pending
    changed=0
    for arms in matched.values():
        for task,*_ in due():
            def claim(arm):
                return arms[arm]["history"][task][-1]["body"]["claims"]
            a,b=claim("engine"),claim("rival")
            changed+=int(a!=b)
            for key,values in claim("ordinary").items():
                if len(values)==1:
                    assert a[key]==b[key]==values
    for (mode,arm),stats in sorted(totals.items()):
        print("BENCH",mode,arm,wire(stats).decode())
    print("PROSPECTIVE",len(owners),"installations",changed,"reports with differing answers")


if __name__=="__main__":
    detached(sys.argv[1],sys.argv[2])
    for wave,path in enumerate(sys.argv[3:],1):
        report=Counter()
        for _,ledger in ledgers(path,wave):
            for task,party,month,rev in due():
                values=ledger["history"][task][-1]["body"]["claims"]
                if any(k.startswith("prior") and len(v)>1 for k,v in values.items()):
                    coverage(ledger,task,party,month,rev,report)
        print("COVER",wave,wire(report).decode())
