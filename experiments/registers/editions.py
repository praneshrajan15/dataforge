"""Synthetic offline publisher. Generate existing records before any consumer runs."""
from random import Random

from judge import expected
from materials import issues, raw, CALENDAR, records
from reference import _positive
from reporting_engine.ports import digest

TIMES=CALENDAR+[80,90]


def returns(spec):
    wave,seed=spec["wave"],spec["seed"]
    for month,docs in issues(wave,seed)+[(None,[]),(None,[])]:
        yield month,docs,raw(wave,seed,month,"fragment")[0] if month else {}


def location(spec,period):
    rows,offers,_=expected(spec,"Group",period,{2:1,3:5,4:6,5:7}[period])
    world,_=Random(f"event/{spec['seed']}/{period}").choice(rows)
    replies={o["id"]:"unknown" if o.get("uncertain") else "yes" if _positive(world,o["test"])
             else "no" for o in offers}
    return world,replies


def library(spec,rev):
    wave,seed=spec["wave"],spec["seed"]
    books=[]
    store={}
    for month,at in [(3,50),(4,60),(5,70)]:
        if TIMES[rev-1]<at:
            break
        rng=Random(f"catalog/{seed}/{month}")
        basis=digest(raw(wave,seed,month,"fragment")[0])
        (bits,links),_=location(spec,month)
        registrar=month<5
        role="Registrar" if registrar else "Board"
        if registrar:
            grid=records(wave,seed,month,"fragment")[0]
            days=sorted({r[2] for r in grid["units"]})
            divide=days[rng.randrange(len(days)-1)]
            ranges=[["began",days[0],divide],["began",divide+1,days[-1]]]
            if wave==2:
                sites=sorted({u[1] for u in grid["units"]})
                rng.shuffle(sites)
                ranges=[["venue",sites[::2]],["venue",sites[1::2]]]
        else:
            ranges=[["opened" if wave==1 else "present",i] for i in (0,1)]
        for part,where in enumerate(ranges):
            def identifier():
                return "book_"+format(rng.getrandbits(48),"012x")
            key=identifier()
            if registrar and wave==2:
                targets=[u for u,s,*_ in grid["units"] if s in where[1]]
                hidden=Random(f"rows/{seed}/{month}/{part}")
                receipts={u:format(hidden.getrandbits(64),"016x") for p,u in links if u in targets}
                first=[[u,receipts.get(u)] for u in targets]
                second=[[receipts[u],p] for p,u in links if u in targets]

                def sheet(cols,lines):
                    hidden.shuffle(lines)
                    step=rng.choice((-1,1))
                    return [r[::step] for r in [cols,*lines]]

                tables=[sheet(["serial","reference"],first),sheet(["folio","previous"],second)]
                rng.shuffle(tables)
                cells=[tables[0][0]+tables[1][0],*tables]
            elif registrar:
                names=["ticket","origin"] if wave==1 else ["serial","previous"]
                targets={u for u,_,t,_,_ in grid["units"] if where[1]<=t<=where[2]}
                rows=[[u,p] for p,u in links if u in targets]
            else:
                names=["opened","present","counted"] if wave==1 else ["entry","closing","admit"]
                rows=[]
                for a,b in [(0,0),(0,1),(1,0),(1,1)]:
                    if (a if wave==1 else b)==part:
                        value=a if a==b else (bits>>(1 if a else 0))&1
                        if part==0 and rev==9 and a!=b:
                            value=1-value
                        rows.append([a,b,value])
            if wave!=2 or not registrar:
                perm=rng.sample(range(len(names)),len(names))
                cells=[[row[j] for j in perm] for row in [names,*rows]]
            payload=dict(grid=cells,salt=format(rng.getrandbits(128),"032x"))
            limited=spec["supply"]=="interrupted"
            entry=dict(id=key,policy=None if registrar else "D",basis=basis,
                      recipient="Group",month=month,headers=cells[0],where=where,origin=None,
                      state="current",complete=True,issued=at,expires=110,commit=digest(payload),
                      optional=limited and part==1)
            if not registrar and part==0 and rev>=8:
                entry.update(state="withdrawn" if rev==8 else "current",issued=80 if rev==8 else 90)
            store[key]=None if entry["optional"] and (month!=4 or seed%2) else payload
            books.append((role,entry))
            # A repeated export, a filtered table, an expired statement and a case-only opinion.
            for changes in (dict(origin=key),dict(complete=False),dict(expires=at),dict(state="advisory")):
                books.append((role,dict(entry,id=identifier(),**changes)))
            books.append(("Board" if registrar else "Registrar",dict(entry,id=identifier())))
    Random(seed+rev).shuffle(books)
    return books,store
