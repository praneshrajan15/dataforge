"""Paired, synthetic, disposable PostgreSQL installations. No project network access."""
import json
import os
import pwd
import sys
import traceback
from importlib.resources import files

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb
from reporting_engine.ports import HOME, connect, digest, read, sign, wire
from reporting_engine.service_media import observe

from time import monotonic
from copy import deepcopy

from editions import returns, location, library, TIMES
from materials import POWERS
from trial import call, emit, service, encode
from check import evaluate


def install(arm, formats, start, principals):
    dbname = "demo"+arm
    with psycopg.connect(host=str(HOME/"socket"), dbname="postgres", autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {dbname}")
        admin.execute(f"REVOKE CONNECT ON DATABASE {dbname} FROM public")
        admin.execute(f"GRANT CONNECT ON DATABASE {dbname} TO broker,observer,recipient")
    path = HOME/dbname
    db = connect(path)
    db.execute(files("reporting_engine").joinpath("003.sql").read_text())
    keys = {role: Ed25519PrivateKey.generate() for role in
            ("owner", "publisher", "recipient", "observer", "broker")}
    public = {name: k.public_key().public_bytes_raw().hex() for name, k in keys.items()}
    for peer in ("recipient", "observer", "broker"):
        key = HOME/peer/"key"
        key.write_bytes(keys[peer].private_bytes_raw())
        os.chown(key, pwd.getpwnam(peer).pw_uid, -1)
        key.chmod(0o400)
    settings=dict(objective="protected-v1", registers={k:t.public_key().public_bytes_raw().hex()
                                                    for k,t in principals.items()})
    authority = sign(keys["owner"], dict(**settings, **public, db=dbname, purpose="report-v2", formats=formats,
                     start=start, rights=["activate","snapshot","ask","publish","observe","review","pending"],
                     actions={k:["issue","correct"] for k in POWERS},periods=[2,3,4,5],
                     powers=POWERS,registrar="Registrar",storage=65536,retain=True,
                     calendar=TIMES, until=120, budget=2, limits=[2,3,30]))
    db.execute("INSERT INTO ticks(t) VALUES(0)")
    db.execute("INSERT INTO mandate VALUES(%s,%s,NULL)", (public["owner"], Jsonb(authority)))
    assert service(path, "activate", 0) == {"active": True}
    emit(arm, "grant", authority)
    return db, path, authority, keys["publisher"]


def issue(db,publisher,grant,previous,rev,material,cache,principals,index):
    period,documents,data=material
    at=TIMES[rev-1]
    tables=data.get("tables",{})
    if rev not in cache:
        cache[rev]=encode(tables,grant["body"]["formats"])
    media=cache[rev]
    page=sign(publisher,dict(grant=digest(grant),rev=rev,at=at,previous=previous,files=digest(media),
              complete=True,period=period,instruments=documents,raw=digest(data),
              materials={k:v for k,v in data.items() if k!="tables"}))
    body=page["body"]
    seals={issuer:sign(key,dict(issuer=issuer,closed=True,event=digest(body),
                 index=[d for role,d in index if role==issuer])) for issuer,key in principals.items()}
    page=sign(publisher,dict(body,seals=seals))
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(6801)")
        db.execute("UPDATE ticks SET t=%s",(at,))
        db.execute("INSERT INTO publications VALUES(%s,%s,%s)",(rev,Jsonb(page),Jsonb(media)))
        if "sql" in media:
            for name,grid in tables.items():
                for i,row in enumerate(grid):
                    db.execute("INSERT INTO inputs VALUES(%s,%s,%s,%s)",(rev,name,i,Jsonb(row)))
        pointer=sign(publisher,dict(head=digest(page),grant=digest(grant)))
        db.execute("INSERT INTO catalog VALUES('offline',%s) ON CONFLICT(id) DO UPDATE "
                   "SET pointer=excluded.pointer",(Jsonb(pointer),))
    return page


def tamper(db,path,publisher,page,task):
    # The publisher cannot sign on behalf of a registrar.
    changed=deepcopy(page["body"])
    changed["seals"]["Registrar"]["body"]["index"]=[]
    forged=sign(publisher,changed)
    def replace(packet):
        db.execute("UPDATE publications SET packet=%s WHERE rev=5",(Jsonb(packet),))
        pointer=sign(publisher,dict(head=digest(packet),grant=packet["body"]["grant"]))
        db.execute("UPDATE catalog SET pointer=%s",(Jsonb(pointer),))
    replace(forged)
    assert "refused" in service(path,"snapshot",task)
    replace(page)


def run(arm,spec,media,principals):
    started=monotonic()
    formats=["csv","xlsx","sql"] if spec["medium"]=="linked" else [spec["medium"]]
    db,path,grant,publisher=install(arm,formats,spec["start"],principals)
    worker="engine" if arm=="engine" else "incumbent"
    binary="warehouse.py" if arm=="rival" else "rival.py"
    cmd=([str(HOME/"base/bin/reporting-engine"),"v2-follow",str(path),"--once"]
         if worker=="engine" else [str(HOME/"base/bin/python"),"-I","-B",binary])
    pages=[]
    history={}
    try:
        for rev,material in enumerate(returns(spec),1):
            index,store=library(spec,rev)
            page=issue(db,publisher,grant,digest(pages[-1]) if pages else "",rev,material,media,
                       principals,index)
            pages.append(page)
            emit(arm,f"source{rev}",page)
            pending=service(path,"pending")
            assert isinstance(pending,list),pending
            if rev==5:
                tamper(db,path,publisher,page,"Group/3/5")
            for task in pending:
                period=int(task.split("/")[1])
                bank=location(spec,period)[1]
                for k,v in {**bank,**{k:json.dumps(v) for k,v in store.items()}}.items():
                    db.execute("INSERT INTO vault VALUES(%s,%s,%s)",(task,k,v))
                moves=[]
                replies=[]
                while True:
                    snap=service(path,"snapshot",task)
                    assert "refused" not in snap,snap
                    context=snap["context"]
                    if rev==5 and not moves:
                        decoy=next(d["id"] for _,d in index if d["origin"])
                        assert "refused" in service(path,"ask",task,id=decoy,context=context)
                    proposal=call(worker,cmd,snap)
                    moves.append([context,proposal])
                    emit(arm,f"move{task}.{len(moves)}",moves[-1])
                    assert "hold" not in proposal,proposal
                    if "ask" not in proposal:
                        break
                    key=proposal["ask"]
                    request=dict(context=context,id=key)
                    if key in store:
                        db.execute("UPDATE vault SET reply='{}' WHERE task=%s AND id=%s",(task,key))
                        assert "refused" in service(path,"ask",task,**request)
                        db.execute("UPDATE vault SET reply=%s WHERE task=%s AND id=%s",
                                   (json.dumps(store[key]),task,key))
                    answer=service(path,"ask",task,**request)
                    assert "refused" not in answer,answer
                    replies.append(answer)
                    assert "refused" in service(path,"ask",task,**request)
                request=dict(context=context,proof=proposal)
                if task in ("Group/3/5","Group/5/8"):
                    bogus=dict(proposal,worlds=proposal["worlds"][:-1])
                    assert "refused" in service(path,"publish",task,context=context,proof=bogus)
                    db.execute("UPDATE ticks SET revoked=true")
                    assert "refused" in service(path,"publish",task,**request)
                    db.execute("UPDATE ticks SET revoked=false")
                    if rev==8:
                        stale=history["Group/5/7"][0][-1][1]
                        assert "refused" in service(path,"publish",task,context=context,proof=stale)
                    assert not db.execute("SELECT 1 FROM archive WHERE task=%s",(task,)).fetchone()
                ticket=service(path,"publish",task,**request)
                assert "refused" not in ticket,ticket
                seen=service(path,"observe",task)
                assert "refused" not in seen,seen
                emit(arm,f"observed{task}",seen)
                if rev==5:
                    assert "refused" in service(path,"publish",task,**request)
                    assert seen==service(path,"observe",task)
                history[task]=[moves,replies,ticket,seen]
            assert service(path,"pending")==[]
        for task,ticket,proof,output in db.execute("TABLE archive"):
            assert ticket==history[task][2] and digest(output)==ticket["body"]["files"]
            assert proof==history[task][0][-1][1]
            assert observe(output,formats)==read(history[task][3],grant["body"]["observer"])["claims"]
            if "sql" in formats:
                assert dict(db.execute("SELECT metric,possible FROM reader WHERE task=%s",
                                       (task,)).fetchall())==proof["claims"]
        view=call("recipient",[str(HOME/"base/bin/reporting-engine"),"v2-explain",str(path)],{})
        assert len(view)==len(history) and all(row["observed"] for row in view),str(view)[:200]
        heads=sorted(k for k, in db.execute("SELECT task FROM current_report"))
        ledger=dict(spec,arm=arm,grant=grant,pages=pages,history=history,heads=heads,
                    seconds=round(monotonic()-started,2))
        emit(arm,"ledger",ledger)
        return evaluate(ledger)
    finally:
        emit(arm,"prefix",dict(delivered=db.execute("SELECT task,ticket FROM archive").fetchall(),
             receipts=db.execute("TABLE observed").fetchall(),reads=db.execute("TABLE answers").fetchall()))
        db.close()


if __name__=="__main__":
    entropy,wave,medium,start,supply=sys.argv[1:]
    spec=dict(seed=int(digest([entropy,wave,medium,start])[:16],16),wave=int(wave),
              medium=medium,start=start,supply=supply,condition="fragment")
    print("PAIR",wire(spec).decode())
    results,media={},{}
    for arm in ("control","engine","rival"):
        principals={name:Ed25519PrivateKey.generate() for name in ("Registrar","Board")}
        try:
            results[arm]=run(arm,spec,media,principals)
            print("SUMMARY",arm,wire(results[arm]).decode())
        except Exception:
            traceback.print_exc()
    assert len(results)==3 and len({v["inputs"] for v in results.values()})==1
