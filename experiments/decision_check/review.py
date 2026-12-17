"""Detached signed replay, with proposed evidence contracts kept separate from receipts."""
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations, product
from pathlib import Path

from evaluate import execute, raw_snapshot, oracle, check_tree
from forensics import ledgers, due, expected, exact
from materials import records
from reference import _positive
from replay import _read, validate
from rival import solve as competing
from reporting_engine.ports import digest, wire
from reporting_engine.understanding.discover import solve
from scoring import alternative_replies, score


def split(rows,test):
    return [[(w,r) for w,r in rows if _positive(w,test)==v] for v in (True,False)]


def greedy(ledger,task,party,month,rev,*,branch=None):
    # Add a one-step useful test to the ordinary path when there is spare budget.
    rows,offers,_=expected(ledger,party,month,rev)
    if branch is None:
        replies=alternative_replies(ledger,month)
        prior=[m[1]["ask"] for m in ledger["history"][task][0][:-1]]
    else:
        replies,baseline=branch
        prior=list(baseline)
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
    compare_branches(matched)


def compare_branches(matched):
    streams=defaultdict(dict)
    for arms in matched.values():
        ledger=arms["engine"]
        streams[ledger["seed"]][ledger["mode"]]=ledger
    assert len(streams)==8
    counts=Counter()
    for versions in streams.values():
        reference=versions["original"]
        for task,party,month,rev in due():
            if party!="Group" or rev not in (5,6):
                continue
            rows,offers,_=expected(reference,party,month,rev)
            legal,base,bounds,protected,best=oracle(rows,offers)
            inputs=raw_snapshot(reference,party,month,rev)
            assert inputs==raw_snapshot(versions["redrawn"],party,month,rev)
            result=check_tree(solve,dict(inputs,objective="protected-v1"),legal,best)
            ids=[o["id"] for o in legal]
            vectors=[]
            for ledger in versions.values():
                bank=alternative_replies(ledger,month)
                vector=tuple(bank[k] for k in ids)
                vectors.append(vector)
                trace=ledger["history"][task][0]
                assert result[vector][3]==tuple(p[1]["ask"] for p in trace[:-1])
            def paired(t):
                return sum(len(t[v][0])-len(base[v][0]) for v in vectors)
            maximum=sum(bounds[v]-len(base[v][0]) for v in vectors)
            counts["actual"]+=paired(result)
            counts["joint"]+=max(map(paired,protected))
            counts["optimalJoint"]+=max(map(paired,best))
            counts["hindsight"]+=maximum
            counts["patterns"]+=len(base)
            benchmark=[]
            optimized=[]
            for v in base:
                n,cost=greedy(reference,task,party,month,rev,branch=(dict(zip(ids,v,strict=True)),base[v][3]))
                benchmark.append(bounds[v]-n)
                optimized.append(bounds[v]-len(result[v][0]))
                counts["fewer"]+=int(n>len(result[v][0]))
                counts["more"]+=int(n<len(result[v][0]))
                counts["plannerCost"]+=result[v][2]
                counts["myopicCost"]+=cost
            counts["worstMyopic"]+=max(benchmark)
            counts["worstPlanner"]+=max(optimized)
            assert sorted(optimized,reverse=True)<=sorted(benchmark,reverse=True)
            if paired(result)<maximum:
                example=max(protected,key=paired)
                print("COUNTER",task,wire(dict(stream=reference["seed"],ids=ids,observations=vectors,
                    chosen=[result[v][3] for v in vectors],alternative=[example[v][3] for v in vectors],
                    joint=paired(example),hindsight=maximum,optimal=max(map(paired,best)),
                    maxima=[sorted({p[v][3] for p in protected if len(p[v][0])==bounds[v]})
                            for v in vectors])).decode())
    print("PRICE",wire(counts).decode())


def historical(ledger,counter):
    """Price complete cold replay, including reports already settled on the signed path."""
    for task,party,month,rev in due():
        rows,offers,vault=expected(ledger,party,month,rev)
        legal,base,_,_,options=oracle(rows,offers)
        v=tuple(vault[o["id"]] for o in legal)
        moves=ledger["history"][task][0]
        assert base[v][3]==tuple(q[1]["ask"] for q in moves[:-1])
        counter["tasks"]+=1
        counter["ordinary"]+=len(base[v][0])
        counter["ordinaryCost"]+=base[v][2]
        count,cost=greedy(ledger,task,party,month,rev,branch=(vault,base[v][3]))
        counter["greedy"]+=count
        counter["greedyCost"]+=cost
        x=dict(raw_snapshot(ledger,party,month,rev),objective="protected-v1")
        for name,worker in (("planner",solve),("rival",competing)):
            path=execute(worker,x,vault)
            leaf=next(p[v] for p in options if p[v][3]==path)
            assert base[v][0]<=leaf[0] and base[v][1]<=leaf[1]
            counter[name]+=len(leaf[0])
            counter[name+"Cost"]+=leaf[2]
            counter[name+"Waste"]+=int(leaf[2]>base[v][2] and leaf[0]==base[v][0])


def replacement(ledger,counter):
    for task,party,month,rev in due():
        if party!="Group" or rev not in (5,6,7):
            continue
        rows,offers,_=expected(ledger,party,month,rev)
        legal,base,_,_,_=oracle(rows,offers)
        # Convert the original adaptive policy into a named guarantee per possible world.
        required=[]
        for world,_ in rows:
            compatible=[b for v,b in base.items() if all(
                a=="unknown" or _positive(world,o["test"])==(a=="yes")
                for o,a in zip(legal,v,strict=True))]
            assert compatible
            required.append(set.union(*(set(b[0]|b[1]) for b in compatible)))
        outcomes=[r for _,r in rows]
        data,_,_=records(ledger["wave"],ledger["seed"],month,ledger["condition"])
        ends={p:t for p,t,_ in data["parents"]}
        tests=defaultdict(dict)
        for u,_,a,_,_ in data["units"]:
            for p in ends:
                tests["pair"][p,u]=tuple([p,u] in w[1] for w,_ in rows)
            for gap in range(32):
                tests["interval"][u,gap]=tuple(any(child==u and a-ends[p]-1<=gap
                                                  for p,child in w[1]) for w,_ in rows)
        if rev==7:
            for bit in (1,2):
                tests["ruling"][bit]=tuple(bool(w[0]&bit) for w,_ in rows)
        # Evaluate every named protection under each answer block.
        def rating(batch):
            blocks=defaultdict(list)
            for i in range(len(rows)):
                blocks[tuple(v[i] for v in batch)].append(i)
            minimum=7
            for indices in blocks.values():
                settled=exact([rows[i] for i in indices])
                if not all(required[i]<=settled for i in indices):
                    return -1
                minimum=min(minimum,sum(k.startswith("prior") for k in settled))
            return minimum

        ordinary=min(len(b[0]) for b in base.values())
        counter["ordinary"]+=ordinary
        counter["tasks"]+=1
        # An information bound, relaxing time, cost and missing responses together.
        listed={o["id"]:tuple(_positive(w,o["test"]) for w,_ in rows)
                for o in offers if o["purpose"]=="report"}
        complete=rating(tuple(listed.values()))
        assert complete>=ordinary
        counter["allPerfectGain"]+=complete-ordinary
        # The existing test must be reliable and fit first, leaving one tick and unit.
        first={listed[o["id"]] for o in legal if not o.get("uncertain")
               and o["cost"]==o["delay"]==1}
        for kind,table in tests.items():
            distinct={v for v in table.values() if len(set(v))>1}
            ceiling=max(rating(batch) for n in range(3) for batch in combinations(distinct,n))
            counter[kind+"Gain"]+=max(0,ceiling-ordinary)
            counter[kind+"Risk"]+=int(ceiling<0)
            single={v:rating([v]) for v in distinct}
            hybrid=max([ordinary,*single.values(),*(rating([v,q]) for v in first for q in distinct)])
            counter[kind+"Hybrid"]+=hybrid-ordinary
            # Either question may fail. Dropping a column cannot improve the guarantee.
            robust=max([ordinary,*(min(single[a],single[b]) for a,b in combinations(distinct,2))])
            counter[kind+"Robust"]+=robust-ordinary
            # Simpler challenger tests the two observations settling the most
            # individual keys alone, then falls back if that batch loses protection.
            def priority(v):
                return -sum(len({(bit,r[k]) for bit,r in zip(v,outcomes,strict=True)})==2
                            for k in outcomes[0] if k.startswith("prior"))
            cheap=sorted(distinct,key=lambda v:(priority(v),v))[:2]
            counter[kind+"Simple"]+=max(0,rating(cheap)-ordinary)


if __name__=="__main__":
    detached(sys.argv[1],sys.argv[2])
    for wave,path in enumerate(sys.argv[3:],1):
        report=Counter()
        tests=Counter()
        full=Counter()
        for _,ledger in ledgers(path,wave):
            historical(ledger,full)
            replacement(ledger,tests)
            for task,party,month,rev in due():
                values=ledger["history"][task][-1]["body"]["claims"]
                if any(k.startswith("prior") and len(v)>1 for k,v in values.items()):
                    coverage(ledger,task,party,month,rev,report)
        print("COVER",wave,wire(report).decode())
        print("PRICE",wave,wire(tests).decode())
        print("PRICE historical",wave,wire(full).decode())
