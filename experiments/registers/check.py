"""Reconstruct justified outcomes from the business calendar, not the worker's path."""
from collections import Counter
from random import Random

from judge import due, expected, totals
from materials import records, POWERS
from reference import _positive
from reporting_engine.ports import digest, read, wire
from editions import TIMES, returns, library


def schedule():
    yield from due()
    yield "Group/5/8","Group",5,8
    yield "Group/5/9","Group",5,9


def reduce_rows(rows,ledger,rev,month,entry,payload):
    assert entry["complete"] and entry["state"]=="current" and entry["origin"] is None
    assert entry["recipient"]=="Group" and entry["month"]==month
    assert entry["issued"]<=TIMES[rev-1] and entry["expires"]>TIMES[rev-1]+2
    assert entry["basis"]==digest(list(returns(ledger))[{3:1,4:5,5:6}[month]][2])
    if payload is None:
        assert entry["optional"]
        return rows
    assert entry["commit"]==digest(payload)
    head,*data=payload["grid"]
    assert head==entry["headers"]
    if month<5:
        units=records(ledger["wave"],ledger["seed"],month,"fragment")[0]["units"]
        if ledger["wave"]==2:
            axis,sites=entry["where"]
            assert axis=="venue" and entry["policy"] is None
            domain={u for u,s,*_ in units if s in sites}
            left,=[g for g in data if "serial" in g[0]]
            right,=[g for g in data if "previous" in g[0]]
            i=left[0].index("serial")
            j=right[0].index("previous")
            assert {row[i] for row in left[1:]}==domain and len(left)==1+len(domain)
            observed={(r[j],l[i]) for l in left[1:] for r in right[1:] if l[1-i]==r[1-j]}
            assert len(observed)==len(right)-1==sum(l[1-i] is not None for l in left[1:])
            return [(w,r) for w,r in rows if {(p,u) for p,u in w[1] if u in domain}==observed]
        axis,lo,hi=entry["where"]
        assert axis=="began" and entry["policy"] is None
        domain={r[0] for r in units if lo<=r[2]<=hi}
        first=head.index("ticket" if "ticket" in head else "serial")
        observed={(r[1-first],r[first]) for r in data}
        assert len(data)==len(observed) and all(u in domain for _,u in observed)
        return [(w,r) for w,r in rows if {(p,u) for p,u in w[1] if u in domain}==observed]
    assert entry["policy"]=="D" and entry["issued"]>=70
    axis,value=entry["where"]
    canonical=["opened","present","counted"] if "opened" in head else ["entry","closing","admit"]
    facts={tuple(row[head.index(k)] for k in canonical) for row in data}
    assert len(data)==len(facts)==2 and all(t[0 if axis=="opened" else 1]==value for t in facts)
    return [(w,r) for w,r in rows if all(c==(a if a==b else (w[0]>>(1-b))&1) for a,b,c in facts)]


def evaluate(ledger):
    grant=read(ledger["grant"],ledger["grant"]["body"]["owner"])
    assert grant["powers"]==POWERS and grant["calendar"]==TIMES and grant["limits"]==[2,3,30]
    assert grant["budget"]==2 and grant["objective"]=="protected-v1" and grant["retain"]
    assert grant["db"]=="demo"+ledger["arm"] and grant["periods"]==[2,3,4,5]
    assert grant["start"]==ledger["start"] and grant["storage"]==65536
    assert grant["formats"]==(["csv","xlsx","sql"] if ledger["medium"]=="linked" else [ledger["medium"]])
    assert set(grant["registers"])=={"Board","Registrar"} and len(set(grant["registers"].values()))==2
    prior=""
    inputs=[]
    inventories={}
    for rev,(packet,(month,docs,raw)) in enumerate(zip(ledger["pages"],returns(ledger),strict=True),1):
        page=read(packet,grant["publisher"])
        assert page==dict(grant=digest(ledger["grant"]),rev=rev,at=TIMES[rev-1],previous=prior,
                          complete=True,period=month,raw=digest(raw),files=page["files"],instruments=docs,
                          materials={k:v for k,v in raw.items() if k!="tables"},seals=page["seals"])
        index,store=library(ledger,rev)
        inventories[rev]=({d["id"]:(author,d) for author,d in index},store)
        for author,key in grant["registers"].items():
            seal=read(page["seals"][author],key)
            assert seal==dict(issuer=author,closed=True,index=[d for who,d in index if who==author],
                              event=digest({k:v for k,v in page.items() if k!="seals"}))
        inputs.append([raw,docs,page["files"],index,store])
        prior=digest(packet)
    counts=Counter()
    heads={}
    assert ledger["history"].keys()=={task for task,*_ in schedule()}
    for task,party,month,rev in schedule():
        moves,receipts,ticket,witness=ledger["history"][task]
        item=read(ticket,grant["recipient"])
        result=read(witness,grant["observer"])
        key=f"{party}/{month}"
        action="correct" if key in heads else "issue"
        assert item["previous"]==digest(heads.get(key,{})) and item["key"]==key
        assert item["grant"]==digest(ledger["grant"]) and item["task"]==task and item["rev"]==rev
        assert item["head"]==digest(ledger["pages"][rev-1])
        assert item["action"]==action and action in grant["actions"][party]
        heads[key]=ticket
        rows,offers,_=expected(ledger,party,month,min(rev,7))
        index,store=inventories[rev]
        old={d["id"]:d for d in offers}
        source=expected(ledger,"Group",month,{2:1,3:5,4:6,5:7}[month])[0]
        true=Random(f"event/{ledger['seed']}/{month}").choice(source)[0]
        used=set()
        paid=at=0
        assert len(moves)==1+len(receipts)
        for (context,request),reply in zip(moves[:-1],receipts,strict=True):
            a=read(reply,grant["broker"])
            k=request["ask"]
            assert k not in used and a==dict(id=k,task=task,before=context["evidence"],db=grant["db"],
                                                reply=a["reply"])
            used.add(k)
            if k in old:
                d=old[k]
                at+=d["delay"]
                paid+=d["cost"]
                assert d["purpose"]=="report" and at<d["until"]
                expected_reply="unknown" if d.get("uncertain") else "yes" if _positive(true,d["test"]) else "no"
                assert a["reply"]==expected_reply
                if a["reply"]!="unknown":
                    rows=[(w,r) for w,r in rows if _positive(w,d["test"])==(a["reply"]=="yes")]
            else:
                at+=1
                paid+=1
                author,entry=index[k]
                assert party=="Group" and author==("Board" if month==5 else "Registrar")
                assert a["reply"]==store[k]
                rows=reduce_rows(rows,ledger,rev,month,entry,a["reply"])
                counts["registers"]+=1
                counts["unavailable"]+=int(a["reply"] is None)
                counts["empty"]+=int(a["reply"] is not None and len(a["reply"]["grid"])==1)
            assert rows and paid<=2 and at<=2
        proposal=moves[-1][1]
        assert item["proof"]==digest(proposal) and item["evidence"]==proposal["evidence"]==moves[-1][0]["evidence"]
        assert item["at"]==TIMES[rev-1]+at<grant["until"]
        supported=totals(rows)
        assert wire(supported)==wire(proposal["claims"])
        assert result==dict(ticket=digest(ticket),task=task,formats=grant["formats"],claims=supported)
        settled=sum(k.startswith("prior") and len(v)==1 for k,v in supported.items())
        counts["resolved"]+=settled
        counts["due"]+=sum(k.startswith("prior") for k in supported)
        counts["changed"]+=sum(k.startswith("prior") and v==[1] for k,v in supported.items())
        counts["reports"]+=1
        counts["exact"]+=int(all(len(v)==1 for v in supported.values()))
        counts["corrections"]+=int(action=="correct")
        counts["cost"]+=paid
        if party=="Group" and rev>=5:
            counts["revision"+str(rev)]+=settled
    assert sorted(t["body"]["task"] for t in heads.values())==ledger["heads"]
    return dict(counts,inputs=digest(inputs))
