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

from materials import CALENDAR, POWERS, issues, raw
from trial import call, emit, issue, service
from scoring import score, alternative_replies


def install(arm, formats, start):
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
    settings={} if arm.startswith("ordinary") else dict(objective="protected-v1")
    authority = sign(keys["owner"], dict(**settings, **public, db=dbname, purpose="report-v2", formats=formats,
                     start=start, rights=["activate","snapshot","ask","publish","observe","review","pending"],
                     actions={k:["issue","correct"] for k in POWERS},periods=[2,3,4,5],
                     powers=POWERS,registrar="Registrar",storage=65536,retain=True,
                     calendar=CALENDAR, until=120, budget=2, limits=[2,3,30]))
    db.execute("INSERT INTO ticks(t) VALUES(0)")
    db.execute("INSERT INTO mandate VALUES(%s,%s,NULL)", (public["owner"], Jsonb(authority)))
    assert service(path, "activate", 0) == {"active": True}
    emit(arm, "grant", authority)
    return db, path, authority, keys["publisher"]


def run(arm,spec,media):
    path=None
    db,path,grant,publisher=install(arm,[spec["medium"]],spec["start"])
    worker="incumbent" if arm=="rival" else "engine"
    cmd=([str(HOME/"base/bin/reporting-engine"),"v2-follow",str(path),"--once"]
         if worker=="engine" else [str(HOME/"base/bin/python"),"-I","-B","rival.py"])
    pages=[]
    history={}
    try:
        for rev,(month,docs) in enumerate(issues(spec["wave"],spec["seed"]),1):
            data=raw(spec["wave"],spec["seed"],month,"fragment")[0] if month else {}
            page=issue(db,publisher,grant,digest(pages[-1]) if pages else "",rev,(month,docs,data),media)
            pages.append(page)
            emit(arm,f"source{rev}",page)
            pending=service(path,"pending")
            assert isinstance(pending,list),pending
            for task in pending:
                period=int(task.split("/")[1])
                bank=alternative_replies(spec,period)
                for k,v in bank.items():
                    db.execute("INSERT INTO vault VALUES(%s,%s,%s)",(task,k,v))
                moves=[]
                replies=[]
                while True:
                    snapshot=service(path,"snapshot",task)
                    assert "refused" not in snapshot,snapshot
                    context=snapshot["context"]
                    proposal=call(worker,cmd,snapshot)
                    moves.append([context,proposal])
                    emit(arm,f"move{task}.{len(moves)}",moves[-1])
                    if "ask" not in proposal:
                        break
                    request=dict(context=context,id=proposal["ask"])
                    if rev==5 and not replies:
                        db.execute("UPDATE ticks SET revoked=true")
                        assert "refused" in service(path,"ask",task,**request)
                        db.execute("UPDATE ticks SET revoked=false")
                        assert "refused" in service(path,"ask",task,id=request["id"],context={})
                        assert not db.execute("SELECT 1 FROM answers WHERE task=%s",(task,)).fetchone()
                    answer=service(path,"ask",task,**request)
                    assert "refused" not in answer,answer
                    replies.append(answer)
                    assert "refused" in service(path,"ask",task,**request)
                request=dict(context=context,proof=proposal)
                if rev==5:
                    bogus=dict(proposal,worlds=proposal["worlds"][:-1])
                    assert "refused" in service(path,"publish",task,context=context,proof=bogus)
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
            assert observe(output,[spec["medium"]])==read(history[task][3],grant["body"]["observer"])["claims"]
            if spec["medium"]=="sql":
                assert dict(db.execute("SELECT metric,possible FROM reader WHERE task=%s",
                                       (task,)).fetchall())==proof["claims"]
        reports=service(path,"review")
        assert all(details["observed"] for _,_,details in reports["editions"])
        heads=sorted(k for k, in db.execute("SELECT task FROM current_report"))
        ledger=dict(spec,arm=arm,grant=grant,pages=pages,history=history,heads=heads)
        emit(arm,"ledger",ledger)
        return score(ledger)
    finally:
        emit(arm,"prefix",dict(delivered=db.execute("SELECT task,ticket FROM archive").fetchall(),
             receipts=db.execute("TABLE observed").fetchall(),reads=db.execute("TABLE answers").fetchall()))
        db.close()


if __name__=="__main__":
    entropy,wave,medium,start,mode=sys.argv[1:]
    spec=dict(seed=int(digest([entropy,wave,medium,start])[:16],16),wave=int(wave),
              medium=medium,start=start,mode=mode,condition="fragment")
    print("PAIR",wire(spec).decode())
    results,media={},{}
    for arm in ("ordinary","engine","rival"):
        try:
            results[arm]=run(arm,spec,media)
            print("SUMMARY",arm,json.dumps(results[arm],separators=(",",":")))
        except Exception:
            traceback.print_exc()
    assert len(results)==3 and len({v["inputs"] for v in results.values()})==1
