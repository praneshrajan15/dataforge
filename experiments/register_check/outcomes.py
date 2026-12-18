"""Offline audit using only the publisher, reference calculations and signed observations."""
import json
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
from editions import library, location, returns, TIMES
from judge import expected, totals
from reference import _positive
from room import ceiling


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


def reproduce(ledger):
    """Separately check the final wheel on the observations of the maintained version."""
    from reporting_engine.understanding import registers
    from reporting_engine.understanding.discover import solve
    from reporting_engine.understanding.admission import certify

    pages=[p["body"] for p in ledger["pages"]]
    source={m:raw for m,_,raw in returns(ledger) if m}
    grant=ledger["grant"]["body"]
    memory={}
    calls=0
    for task,party,month,rev in schedule():
        raw=source[month]
        directory=registers.verify_directory(pages[rev-1],grant)
        x=dict(raw,recipient=party,period=month,asof=TIMES[rev-1],powers=grant["powers"],
               registrar=grant["registrar"],budget=2,answers={},now=0,objective="protected-v1",
               papers=raw["papers"]+[d for p in pages[:rev] for d in p["instruments"]],
               decision_due=2,due=3,horizon=30)
        allowed=registers.prepare(x,registers.scope(directory,party,month),digest(raw))
        moves,replies,_,_=ledger["history"][task]
        for i,(context,recorded) in enumerate(moves):
            assert context["evidence"]==digest(x) and context["cache"]==digest(memory)
            actual=solve(json.loads(wire(x)),memory)
            calls+=1
            assert wire(actual)==wire(recorded),(task,i)
            if i<len(replies):
                key=recorded["ask"]
                value=replies[i]["body"]["reply"]
                if key in allowed:
                    registers.apply(x,key,value,allowed)
                else:
                    test,=[o for o in raw["menu"] if o["id"]==key]
                    x["answers"][key]=value
                    x["now"]+=test["delay"]
                    x["budget"]-=test["cost"]
            else:
                certify(x,actual,memory)
                if len(actual["rule"]["masks"])==1:
                    memory[actual["learning"]["key"]]=actual["rule"]
    return calls


def audit(path,sha,wave,latest):
    draw,packets=_read(Path(path))
    assert draw[:2]==[sha,str(wave)]
    pending=set(product(("csv","xlsx","sql","linked"),("catalog","supplied"),
                        ("reliable","interrupted"),("control","engine","rival")))
    by_cell=defaultdict(dict)
    results=defaultdict(Counter)
    identities=set()
    calls=0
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
        if latest and arm=="engine":
            calls+=reproduce(ledger)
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
                if possible>urgent(exact(a)):
                    safe=ceiling(arms["control"],task,month,rev)
                    assert urgent(exact(a))<=safe<=possible
                    c["protectedMiss"]+=safe-urgent(exact(a))
                    print("CHECK option",l,m,s,task,urgent(exact(a)),safe,possible)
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
    if latest:
        print("CHECK final wheel",wave,calls,"matching calls")
    return draw[2],by_cell


def maintenance(original,updated):
    """Compare the same underlying materials across two installed versions."""
    assert original.keys()==updated.keys()
    changes=defaultdict(Counter)
    for key,arms in original.items():
        for arm,first in arms.items():
            last=updated[key][arm]
            stats=changes[key[0],arm]
            assert first["seed"]==last["seed"]
            for a,b in zip(first["pages"],last["pages"],strict=True):
                for name in ("raw","materials","instruments","period","at"):
                    assert a["body"][name]==b["body"][name]
            for task,*_ in schedule():
                def observation(ledger):
                    _,receipts,_,seen=ledger["history"][task]
                    return seen["body"]["claims"],len(receipts)
                old,prior_reads=observation(first)
                new,reads=observation(last)
                assert not any(old[k]!=new[k] for k in exact(old)&exact(new))
                gain=urgent(exact(new)-exact(old))
                stats["new"]+=gain
                stats["lost"]+=urgent(exact(old)-exact(new))
                stats["otherLost"]+=len(exact(old)-exact(new))-urgent(exact(old)-exact(new))
                stats["extraReads"]+=reads-prior_reads
                stats["moreForNoGain"]+=int(reads>prior_reads and not gain)
    for key,stats in sorted(changes.items()):
        print("CHECK maintenance",*key,wire(stats).decode())


if __name__=="__main__":
    previous={}
    for i,arg in enumerate(sys.argv[1:]):
        path,sha,wave=arg.split(",")
        print("CHECK draw",sha,wave)
        seed,cells=audit(path,sha,int(wave),i>=2)
        if seed in previous:
            maintenance(previous[seed],cells)
        previous[seed]=cells
