"""Validate publication, branch choice, evidence, correction and observed decision separately."""
from collections import Counter
from random import Random

from evaluate import oracle, raw_snapshot, check_questions
from forensics import due, expected, exact
from judge import totals
from materials import issues, raw, CALENDAR, POWERS
from reference import _positive
from reporting_engine.ports import digest, read, wire
from reporting_engine.understanding.admission import certify


def alternative_replies(ledger,month):
    rev={2:1,3:5,4:6,5:7}[month]
    rows,offers,answers=expected(ledger,"Group",month,rev)
    if ledger["mode"]=="redrawn" and month in (3,4):
        # The partial extract does not close the universe of true transfers.
        world,_=Random(f"independent/{ledger['seed']}/{month}").choice(rows)
        answers={o["id"]:("unknown" if o.get("uncertain") else
                 "yes" if _positive(world,o["test"]) else "no") for o in offers}
    return answers


def simple(offers,prior,vault,rows):
    """Follow the old policy, then spend slack on the first distinguishing transfer."""
    at=cost=0
    used=[]
    while True:
        candidates=[o for o in offers if o["id"] not in used and o["purpose"]=="report"
                    and o["delay"]+at<=2 and o["cost"]+cost<=2 and at+o["delay"]<o["until"]]
        if len(used)<len(prior):
            pick,=[o for o in candidates if o["id"]==prior[len(used)]]
        else:
            if all(len(v)==1 for k,v in totals(rows).items() if k.startswith("prior")):
                break
            options=[o for o in candidates if not o.get("uncertain") and
                     len({_positive(w,o["test"]) for w,_ in rows})>1]
            if not options:
                break
            pick=min(options,key=lambda o:o["id"])
        cost+=pick["cost"]
        at+=pick["delay"]
        answer=vault[pick["id"]]
        used.append(pick["id"])
        rows=[(w,r) for w,r in rows if answer=="unknown" or _positive(w,pick["test"])==(answer=="yes")]
    return sum(k.startswith("prior") for k in exact(rows)),cost


def score(ledger):
    signed=ledger["grant"]
    grant=read(signed,signed["body"]["owner"])
    arm=ledger["arm"]
    assert grant["db"]=="demo"+arm and grant["purpose"]=="report-v2" and grant["retain"]
    assert grant.get("objective")==(None if arm=="ordinary" else "protected-v1")
    assert grant["calendar"]==CALENDAR and grant["powers"]==POWERS and grant["limits"]==[2,3,30]
    assert grant["budget"]==2 and grant["periods"]==[2,3,4,5] and grant["start"]==ledger["start"]
    assert grant["formats"]==[ledger["medium"]] and grant["until"]==120 and grant["storage"]==65536
    assert grant["rights"]==["activate","snapshot","ask","publish","observe","review","pending"]
    previous=""
    inputs=[]
    for rev,(page,(month,docs)) in enumerate(zip(ledger["pages"],issues(ledger["wave"],ledger["seed"]),
                                                strict=True),1):
        material=raw(ledger["wave"],ledger["seed"],month,"fragment")[0] if month else {}
        p=read(page,grant["publisher"])
        assert p==dict(rev=rev,period=month,at=CALENDAR[rev-1],previous=previous,raw=digest(material),
                       files=p["files"],grant=digest(signed),instruments=docs,complete=True,
                       materials={k:v for k,v in material.items() if k!="tables"})
        inputs.append([p["files"],p["raw"],docs])
        previous=digest(page)
    assert ledger["history"].keys()=={task for task,*_ in due()}
    memory={}
    latest={}
    counts=Counter()
    for task,party,month,rev in due():
        moves,replies,ticket,witness=ledger["history"][task]
        t=read(ticket,grant["recipient"])
        observed=read(witness,grant["observer"])
        key=f"{party}/{month}"
        assert (t["task"],t["key"],t["rev"])==(task,key,rev)
        assert t["grant"]==digest(signed) and t["head"]==digest(ledger["pages"][rev-1])
        assert t["action"]==("correct" if key in latest else "issue") and t["action"] in grant["actions"][party]
        assert t["previous"]==digest(latest.get(key,{}))
        latest[key]=ticket
        x=raw_snapshot(ledger,party,month,rev)
        if "objective" in grant:
            x["objective"]=grant["objective"]
        rows,offers,_=expected(ledger,party,month,rev)
        vault=alternative_replies(ledger,month)
        legal,base,bounds,safe,options=oracle(rows,offers)
        vector=tuple(vault[o["id"]] for o in legal)
        orig=base[vector]
        cheap,expense=simple(offers,orig[3],vault,rows)
        counts["simpleGain"]+=cheap-len(orig[0])
        counts["simpleCost"]+=expense
        counts["ceiling"]+=bounds[vector]-len(orig[0])
        counts["safe"]+=max(len(p[vector][0]) for p in safe)-len(orig[0])
        assert len(moves)==len(replies)+1
        possible=rows
        asked=[]
        for i,(context,response) in enumerate(moves):
            assert context==dict(db=grant["db"],head=t["head"],task=task,previous=t["previous"],
                                 evidence=digest(x),cache=digest(memory),edit=0)
            if i==len(replies):
                break
            q=response["ask"]
            offer,=[o for o in legal if o["id"]==q]
            reply=read(replies[i],grant["broker"])
            assert reply==dict(db=grant["db"],task=task,id=q,reply=vault[q],before=digest(x))
            assert q not in asked
            asked.append(q)
            x["answers"][q]=vault[q]
            x["now"]+=offer["delay"]
            x["budget"]-=offer["cost"]
            assert x["now"]<=2 and x["now"]<offer["until"] and x["budget"]>=0
            if vault[q]!="unknown":
                possible=[(w,r) for w,r in possible if _positive(w,offer["test"])==(vault[q]=="yes")]
        assert tuple(asked) in {p[vector][3] for p in (options if arm!="ordinary" else [base])}
        assert t["at"]==CALENDAR[rev-1]+x["now"] and t["at"]<grant["until"]
        assert t["proof"]==digest(response) and t["evidence"]==digest(x)
        assert observed==dict(ticket=digest(ticket),task=task,formats=grant["formats"],claims=totals(possible))
        assert wire(observed["claims"])==wire(response["claims"])
        missing={}
        certify(x,response,memory,explain=True,records=missing)
        check_questions(response,missing,rows,offers)
        if len(response["rule"]["masks"])==1:
            memory[response["learning"]["key"]]=response["rule"]
        now=exact(possible)
        assert (orig[0]|orig[1])<=now
        count=sum(k.startswith("prior") for k in now)
        counts["gain"]+=count-len(orig[0])
        counts["otherGain"]+=len(now)-count-len(orig[1])
        counts["resolved"]+=count
        counts["cost"]+=2-x["budget"]
        counts["waste"]+=int(2-x["budget"]>orig[2] and count==len(orig[0]))
        counts["reads"]+=len(asked)
        counts["deliveries"]+=1
        counts["corrections"]+=int(t["action"]=="correct")
    assert ledger["heads"]==sorted(v["body"]["task"] for v in latest.values())
    return dict(counts,inputs=digest(inputs))
