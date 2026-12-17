"""Offline audit using only the publisher, reference calculations and signed observations."""
import re
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import product
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from reporting_engine.ports import digest, wire
from replay import _read
from check import evaluate, reduce_rows, schedule
from editions import library, location, TIMES
from judge import expected, totals
from reference import _positive


def validate(packets):
    ledger=packets["ledger"]
    assert ledger["grant"]==packets["grant"]
    assert ledger["pages"]==[packets[f"source{i}"] for i in range(1,10)]
    expected={"grant","prefix","ledger"}|{f"source{i}" for i in range(1,10)}
    delivered,receipts,reads=[],[],[]
    for task,(moves,answers,ticket,seen) in ledger["history"].items():
        delivered.append([task,ticket])
        receipts.append([task,seen])
        expected.add("observed"+task)
        assert packets["observed"+task]==seen
        for i,move in enumerate(moves,1):
            name=f"move{task}.{i}"
            expected.add(name)
            assert packets[name]==move
        for i,answer in enumerate(answers):
            reads.append([task,i,answer])
    assert expected==packets.keys()
    for field,rows in (("delivered",delivered),("receipts",receipts),("reads",reads)):
        assert sorted(packets["prefix"][field])==sorted(rows)
    return ledger


def exact(claims):
    return {k for k,v in claims.items() if len(v)==1}


def urgent(keys):
    return sum(k.startswith("prior") for k in keys)


def bound(ledger,month,rev,protected):
    """All legal purchases with hindsight. Only protect the realized old answers here."""
    rows,offers,_=expected(ledger,"Group",month,min(rev,7))
    answers=location(ledger,month)[1]
    index,store=library(ledger,rev)
    options=[]
    for o in offers:
        if o["purpose"]=="report":
            reply=answers[o["id"]]
            accept=[i for i,(w,r) in enumerate(rows) if reply=="unknown" or
                    _positive(w,o["test"])==(reply=="yes")]
            options.append((o["cost"],o["delay"],o["until"],set(accept)))
    for issuer,d in index:
        if (d["month"]!=month or issuer!=("Registrar" if month<5 else "Board")
                or not d["complete"] or d["origin"] or d["state"]!="current"
                or d["expires"]<=TIMES[rev-1]+2):
            continue
        kept=reduce_rows(rows,ledger,rev,month,d,store[d["id"]])
        options.append((1,1,3,{i for i,r in enumerate(rows) if r in kept}))

    def best(pool,remaining,t=0,cost=0):
        assert pool
        stable=exact(totals([rows[i] for i in pool]))
        yield urgent(stable) if protected<=stable else -1
        for i,(price,delay,until,ok) in enumerate(remaining):
            if t+delay<=2 and t+delay<until and cost+price<=2:
                yield from best(pool&ok,remaining[:i]+remaining[i+1:],t+delay,cost+price)
    actual=max(best(set(range(len(rows))),options))
    everything=set(range(len(rows))).intersection(*(q[3] for q in options))
    assert everything
    return actual,urgent(exact(totals([rows[i] for i in everything])))


def attacks(original):
    for fault in ("missing","source","read","receipt","withdrawal","prefix","stale"):
        copy=deepcopy(original)
        ledger=copy["ledger"]
        history=ledger["history"]
        if fault=="missing":
            del history["Local/3/2"]
        elif fault=="source":
            ledger["pages"][4]["body"]["seals"]["Board"]["body"]["closed"]=False
        elif fault=="read":
            reply=next(r for _,rs,_,_ in history.values() for r in rs)
            reply["body"]["reply"]=False
        elif fault=="receipt":
            history["Group/3/5"][3]["body"]["claims"]["total"]=[999]
        elif fault=="withdrawal":
            history["Group/5/8"]=history["Group/5/7"]
        elif fault=="stale":
            ledger["heads"]=[]
        else:
            copy["prefix"]["delivered"].pop()
        try:
            evaluate(validate(copy))
        except (AssertionError,KeyError,ValueError,InvalidSignature):
            continue
        raise AssertionError(fault)


def audit(path,sha,wave):
    draw,packets=_read(Path(path))
    assert draw[:2]==[sha,str(wave)]
    pending=set(product(("csv","xlsx","sql","linked"),("catalog","supplied"),
                        ("reliable","interrupted"),("control","engine","rival")))
    by_cell=defaultdict(dict)
    results=defaultdict(Counter)
    identities=set()
    matched={}
    for (name,arm),pieces in sorted(packets.items()):
        ledger=validate(pieces)
        n,m,s,l=re.fullmatch(r"compare \((\w+) (\w+) (\w+) (\w+)\)",name).groups()
        assert int(n)==wave==ledger["wave"]
        assert ledger["seed"]==int(digest([draw[2],n,m,s])[:16],16)
        assert ledger["arm"]==arm and ledger["condition"]=="fragment"
        assert (m,s,l)==(ledger["medium"],ledger["start"],ledger["supply"])
        pending.remove((m,s,l,arm))
        owner=ledger["grant"]["body"]["owner"]
        assert owner not in identities
        identities.add(owner)
        stats=evaluate(ledger)
        source=stats.pop("inputs")
        assert source==matched.setdefault(name,source)
        stats["seconds"]=round(ledger["seconds"],2)
        results[l,arm].update(stats)
        by_cell[l,m,s][arm]=ledger
        if (arm,m,s,l)==("engine","csv","catalog","reliable"):
            attacks(pieces)
    assert not pending
    differences=defaultdict(Counter)
    for (l,m,s),arms in sorted(by_cell.items()):
        c=differences[l]
        for task,party,month,rev in schedule():
            def claims(who):
                return arms[who]["history"][task][3]["body"]["claims"]
            before,a,b=map(claims,["control","engine","rival"])
            settled=exact(before)
            for after in (a,b):
                assert all(after[k]==before[k] for k in settled)
            c["different"]+=int(a!=b)
            c["wins"]+=int(urgent(exact(a))>urgent(exact(b)))
            c["losses"]+=int(urgent(exact(b))>urgent(exact(a)))
            gain=urgent(exact(a)-settled)
            c["gain"]+=gain
            c["fresh"]+=gain if rev<=7 else 0
            c["reportsImproved"]+=int(gain>0)
            if rev>=5 and party=="Group":
                possible,all_facts=bound(arms["engine"],month,rev,settled)
                assert min(possible,all_facts)>=max(urgent(exact(a)),urgent(exact(b)))
                c["hindsightMiss"]+=possible-urgent(exact(a))
                c["insufficient"]+=7-all_facts
                c["budget"]+=all_facts-possible
                if (m,s)==("csv","catalog"):
                    print("TRACE",l,task,wire(dict(old=urgent(settled),engine=urgent(exact(a)),
                          rival=urgent(exact(b)),added=sorted(k for k in exact(a)-settled if k.startswith("prior")),
                          claims={k:v for k,v in a.items() if k.startswith("prior")})).decode())
    for k,v in sorted(results.items()):
        print("CREDIT",wave,*k,wire(v).decode())
    for l,v in sorted(differences.items()):
        print("COMPARED",wave,l,wire(v).decode())
    print("CHECK",wave,len(identities),"installations, seven corrupted packets refused")


if __name__=="__main__":
    for arg in sys.argv[1:]:
        path,sha,wave=arg.split(",")
        audit(path,sha,int(wave))
