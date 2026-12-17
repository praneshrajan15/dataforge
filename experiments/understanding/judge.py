"""Audit signed reader facts against the publisher's business schedule and a separate evaluator."""
from __future__ import annotations

from collections import Counter
from random import Random

from reporting_engine.ports import digest, read, wire
from reference import _assignments, _options, _positive
from materials import issues, raw, records

TIMES=(10,20,30,40,50,60,70)


def due():
    # Original obligations, two replacements and a binding precedent after withdrawal.
    for rev,period in enumerate([2,3,3,3,3,4,5],1):
        for party in (["Group"] if rev in (3,4,5) else ["Group","Local"]):
            yield f"{party}/{period}/{rev}",party,period,rev


def expected(ledger,party,period,rev):
    wave,seed=ledger["wave"],ledger["seed"]
    grid,offers,vault=records(wave,seed,period,ledger["condition"])
    broad=party=="Group" and rev==7
    by_unit=party=="Group" and rev in (5,6)
    threshold=Random(seed).randrange(1,4)
    ends={p:t for p,t,_ in grid["parents"]}
    rows=[]
    for links in _assignments(grid):
        previous={u:ends[p] for p,u in links}
        for alt in range(4 if broad else 1):
            groups={s:[] for _,s,*_ in grid["units"]}
            result={}
            for u,s,a,b,f in grid["units"]:
                new=1<=a<=grid["end"]
                live=a<=grid["end"]<=b
                resume=u in previous and a<=previous[u]+threshold+1
                if broad:
                    admitted=new if new==live else bool(alt & (1 if live else 2))
                elif by_unit and wave==2:
                    admitted=(new and not resume) or (live and f==0)
                elif by_unit:
                    admitted=live and (f==0 or resume)
                else:
                    admitted=live if rev==3 else new
                if admitted:
                    groups[s].append(u)
                result["member"+u]=int(admitted)
                result["prior"+u]=int(bool(f)!=admitted)
            for s,group in groups.items():
                result["site"+s]=len(group) if by_unit else int(bool(group))
            result["total"]=sum(value for k,value in result.items() if k.startswith("site"))
            result["priorPortfolio"]=int(result["total"]<2)
            rows.append(([alt,links],result))
    return rows,offers,vault


def totals(rows):
    return {k:sorted({r[k] for _,r in rows}) for k in rows[0][1]}


def attainable(rows,offers,vault,at=0,left=2):
    """Hindsight only. Keep jointly achievable sets separate from their union."""
    exact=frozenset(k for k,v in totals(rows).items() if k.startswith("prior") and len(v)==1)
    yield exact
    for i,o in enumerate(offers):
        arrival=at+o["delay"]
        if o["purpose"]!="report" or arrival>2 or arrival>=o["until"] or o["cost"]>left:
            continue
        reply=vault[o["id"]]
        if reply=="unknown":
            continue
        possible=[(w,r) for w,r in rows if _positive(w,o["test"])==(reply=="yes")]
        assert possible
        yield from attainable(possible,offers[:i]+offers[i+1:],vault,arrival,left-o["cost"])


def audit(ledger):
    authority=ledger["grant"]
    grant=read(authority,authority["body"]["owner"])
    assert grant["purpose"]=="report-v2" and grant["budget"]==2 and grant["calendar"]==list(TIMES)
    assert grant["limits"]==[2,3,30] and grant["periods"]==[2,3,4,5] and grant["storage"]==65536
    assert grant["powers"]=={"Group":["Board"],"Local":["Board"]} and grant["registrar"]=="Registrar"
    assert grant["start"]==ledger["start"] and set(grant["formats"])==(
        {"sql","csv","xlsx"} if ledger["medium"]=="linked" else {ledger["medium"]})
    wave,seed=ledger["wave"],ledger["seed"]
    previous=""
    papers,media,source={},{},{}
    for n,(packet,(period,docs)) in enumerate(zip(ledger["pages"],issues(wave,seed),strict=True),1):
        data=raw(wave,seed,period,ledger["condition"])[0] if period else {}
        page=read(packet,grant["publisher"])
        assert page==dict(previous=previous,period=period,at=TIMES[n-1],rev=n,grant=digest(authority),
                          files=page["files"],complete=True,instruments=docs,raw=digest(data),
                          materials={k:v for k,v in data.items() if k!="tables"})
        previous=digest(packet)
        media[n]=[page["files"],page["raw"],docs]
        if period:
            source[period]=data
        papers[n]=papers.get(n-1,[])+docs
    assert set(ledger["history"])=={task for task,*_ in due()}
    count=Counter()
    last,cache={},{}
    for task,party,month,rev in due():
        key=party+"/"+str(month)
        moves,answers,ticket,receipt=ledger["history"][task]
        t=read(ticket,grant["recipient"])
        seen=read(receipt,grant["observer"])
        assert t["task"]==task and t["key"]==key and t["previous"]==digest(last.get(key,{}))
        assert t["action"]==("correct" if key in last else "issue") and t["action"] in grant["actions"][party]
        assert t["rev"]==rev and t["head"]==digest(ledger["pages"][rev-1]) and t["grant"]==digest(authority)
        last[key]=ticket
        material=source[month]
        x=dict(material,recipient=party,period=month,asof=TIMES[rev-1],powers=grant["powers"],
               registrar="Registrar",papers=material["papers"]+papers[rev],budget=2,now=0,
               decision_due=2,due=3,horizon=30,answers={})
        rows,offers,vault=expected(ledger,party,month,rev)
        reachable=list(attainable(rows,offers,vault))
        assert offers==x["menu"] and len(moves)==len(answers)+1
        for i,(ctx,decision) in enumerate(moves):
            assert ctx==dict(task=task,evidence=digest(x),cache=digest(cache),edit=0,
                             previous=t["previous"],db=grant["db"],head=t["head"])
            choices=_options(x,rows,offers,x["now"],x["budget"])
            best=max(choices.values())
            if i==0:
                count["guaranteed"]+=best[0]
                count["guaranteedOther"]+=best[1]
            assert choices[decision.get("ask")]==best
            if i==len(answers):
                break
            request=decision["ask"]
            offer,=[o for o in offers if o["id"]==request]
            offers=[o for o in offers if o["id"]!=request]
            answer=read(answers[i],grant["broker"])
            assert answer==dict(db=grant["db"],id=request,task=task,before=digest(x),reply=vault[request])
            reply=answer["reply"]
            if reply!="unknown":
                rows=[(w,r) for w,r in rows if _positive(w,offer["test"])==(reply=="yes")]
            x["answers"][request]=reply
            x["now"]+=offer["delay"]
            x["budget"]-=offer["cost"]
            count["cost"]+=offer["cost"]
            count["reads"]+=1
        expected_values=totals(rows)
        assert wire(decision["claims"])==wire(seen["claims"])==wire(expected_values)
        assert t["proof"]==digest(decision) and t["evidence"]==decision["evidence"]==digest(x)
        assert t["at"]==TIMES[rev-1]+x["now"] and x["now"]<=3 and t["at"]<grant["until"]
        assert seen==dict(task=task,formats=grant["formats"],ticket=digest(ticket),claims=expected_values)
        use=decision["learning"]
        assert use["hit"]==(use["key"] in cache)
        if use["hit"]:
            assert cache[use["key"]]==decision["rule"]
            count["reuse"]+=1
            count["forward"]+=int(month==4)
        if grant["retain"] and len(decision["rule"]["masks"])==1:
            cache[use["key"]]=decision["rule"]
        count["peakBytes"]=max(count["peakBytes"],len(wire(cache)))
        count["corrections"]+=int(t["action"]=="correct")
        count["deliveries"]+=1
        settled={k for k,v in expected_values.items() if k.startswith("prior") and len(v)==1
                 and x["now"]<=2}
        count["avoidable"]+=max(map(len,reachable))-len(settled)
        count["alternativeKeys"]+=len(set.union(set(),*reachable)-settled)
        count["unavoidable"]+=sum(k.startswith("prior") and not any(k in r for r in reachable)
                                  for k in expected_values)
        count["policyOpen"]+=sum(k.startswith("prior") and len(v)>1 and rev==7
                                 for k,v in expected_values.items())
        for k,v in seen["claims"].items():
            if k.startswith("prior"):
                if x["now"]>2 or len(v)>1:
                    count["open"]+=1
                else:
                    count["changed" if v==[1] else "unchanged"]+=1
                    count["resolved"]+=1
            else:
                count["exact" if len(v)==1 else "qualified"]+=1
    assert ledger["heads"]==sorted(t["body"]["task"] for t in last.values())
    assert count["resolved"]>=count["guaranteed"] and count["exact"]>=count["guaranteedOther"]
    assert count["corrections"]==3 and bool(count["forward"])==grant["retain"]
    return dict(count,sources=digest(media),seconds=ledger["seconds"])
