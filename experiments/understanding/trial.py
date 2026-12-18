"""Offline publisher and supervisor. Isolated principals see only their current authority."""
import base64
import csv
import io
import grp
import json
import os
import pwd
import subprocess
import sys
import traceback
import zlib
from time import monotonic
from importlib.resources import files

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb
from reporting_engine.ports import HOME, connect, digest, read, sign, wire
from reporting_engine.service_media import observe

from materials import issues, raw, POWERS, CALENDAR
from judge import audit


def emit(arm, label, value):
    encoded = base64.b64encode(zlib.compress(wire(value), 9)).decode()
    for i in range(0, len(encoded), 3000):
        print("SEALED", arm, label, i//3000, encoded[i:i+3000], flush=True)


def call(user, args, request):
    peer = pwd.getpwnam(user)
    groups = [grp.getgrnam("readers").gr_gid] if user in ("recipient", "broker", "observer") else []
    result = subprocess.run(args, input=wire(request), user=peer.pw_uid, group=peer.pw_gid,
                            extra_groups=groups, stdout=subprocess.PIPE, check=True, timeout=48,
                            cwd=HOME/user, env={"HOME": str(HOME/user), "LANG": "C.UTF-8",
                            "PATH": "/usr/bin:/bin", "GITHUB_ACTIONS": "true",
                            "PYTHONDONTWRITEBYTECODE": "1"})
    return json.loads(result.stdout)


def service(path, action, task=None, **fields):
    peer = {"ask": "broker", "observe": "observer"}.get(action, "recipient")
    return call(peer, [str(HOME/"base/bin/python"), "-B", "-I", "-m", "reporting_engine.understanding.receiver",
                       str(path)], dict(action=action, task=task, **fields))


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
    authority = sign(keys["owner"], dict(**public, db=dbname, purpose="report-v2", formats=formats,
                     start=start, rights=["activate","snapshot","ask","publish","observe","review","pending"],
                     actions={k:["issue","correct"] for k in POWERS},periods=[2,3,4,5],
                     powers=POWERS,registrar="Registrar",storage=65536,retain=arm.endswith("keep"),
                     calendar=CALENDAR, until=120, budget=2, limits=[2,3,30]))
    db.execute("INSERT INTO ticks(t) VALUES(0)")
    db.execute("INSERT INTO mandate VALUES(%s,%s,NULL)", (public["owner"], Jsonb(authority)))
    assert service(path, "activate", 0) == {"active": True}
    emit(arm, "grant", authority)
    return db, path, authority, keys["publisher"]


def encode(tables,formats):
    files={f:{} for f in formats}
    for name,grid in tables.items():
        if "sql" in formats:
            files["sql"][name]=digest(grid)
        if "csv" in formats:
            output=io.StringIO(newline="")
            csv.writer(output).writerows(grid)
            files["csv"][name]=output.getvalue()
        if "xlsx" in formats:
            import openpyxl
            workbook=openpyxl.Workbook()
            workbook.active.title=name
            for row in grid:
                workbook.active.append(row)
            buf=io.BytesIO()
            workbook.save(buf)
            files["xlsx"][name]=base64.b64encode(buf.getvalue()).decode()
    return files


def issue(db,publisher,grant,previous,rev,material,cache):
    period,documents,data=material
    at=CALENDAR[rev-1]
    tables=data.get("tables",{})
    if rev not in cache:
        cache[rev]=encode(tables,grant["body"]["formats"])
    media=cache[rev]
    page=sign(publisher,dict(grant=digest(grant),rev=rev,at=at,previous=previous,files=digest(media),
              complete=True,period=period,instruments=documents,raw=digest(data),
              materials={k:v for k,v in data.items() if k!="tables"}))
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


def guards(db,path,task,request):
    def refused(**changes):
        denial=service(path,"publish",task,**dict(request,**changes))
        assert "refused" in denial,denial
        assert not db.execute("SELECT 1 FROM archive WHERE task=%s",(task,)).fetchone()
        return denial["refused"]

    for alter,undo in [("revoked=true","revoked=false"),("edit=1","edit=0"),("t=120","t=30")]:
        db.execute("UPDATE ticks SET "+alter)
        refused()
        db.execute("UPDATE ticks SET "+undo)
    refused(context={})
    original,=db.execute("SELECT files FROM publications WHERE rev=2").fetchone()
    db.execute("UPDATE publications SET files='{}' WHERE rev=2")
    refused()
    db.execute("UPDATE publications SET files=%s WHERE rev=2",(Jsonb(original),))
    damaged=dict(request["proof"])
    damaged["worlds"]=damaged["worlds"][1:]
    assert refused(proof=damaged)=="incomplete possibilities"
    print("GUARDS revoked, expired, protected, stale, changed input and incomplete proof")


def run(arm,wave,seed,medium,start,condition,cache):
    started=monotonic()
    formats=["csv","sql","xlsx"] if medium=="linked" else [medium]
    db,path,grant,publisher=install(arm,formats,start)
    who="engine" if arm.startswith("engine") else "incumbent"
    command=([str(HOME/"base/bin/reporting-engine"),"v2-follow",str(path),"--once"] if who=="engine"
             else [str(HOME/"base/bin/python"),"-B","-I","maintained.py"])
    previous=""
    history,pages,bank={},[],{}
    stale=None
    try:
        for rev,(period,docs) in enumerate(issues(wave,seed),1):
            data={}
            if period:
                data,bank[period]=raw(wave,seed,period,condition)
            page=issue(db,publisher,grant,previous,rev,(period,docs,data),cache)
            pages.append(page)
            previous=digest(page)
            emit(arm,f"source{rev}",page)
            pending=service(path,"pending")
            assert isinstance(pending,list),pending
            if stale and rev==6:
                assert "refused" in service(path,"publish",stale[0],**stale[1])
            for task in pending:
                party,month,_=task.split("/")
                for key,value in bank[int(month)].items():
                    db.execute("INSERT INTO vault VALUES(%s,%s,%s)",(task,key,value))
                moves=[]
                while True:
                    snapshot=service(path,"snapshot",task)
                    assert "refused" not in snapshot,snapshot
                    proposal=call(who,command,snapshot)
                    if not wave and arm=="enginekeep" and not history:
                        host=[str(HOME/"app/bin/dataforge"),"report","autonomous","understand",
                              str(path),"discover"]
                        discovery=call(who,host,snapshot)
                        assert discovery["proposal"]==proposal
                        print("MIRROR",discovery["history"])
                    ctx=snapshot["context"]
                    moves.append([ctx,proposal])
                    emit(arm,f"move{task}.{len(moves)}",moves[-1])
                    if "ask" not in proposal:
                        break
                    reply=service(path,"ask",task,context=ctx,id=proposal["ask"])
                    assert "refused" not in reply,reply
                assert "hold" not in proposal,proposal
                request=dict(proof=proposal,context=ctx)
                if not wave and rev==3:
                    guards(db,path,task,request)
                ticket=service(path,"publish",task,**request)
                assert "refused" not in ticket,ticket
                if rev==3:
                    # Lost acknowledgment. A competing retry cannot create another edition.
                    assert "refused" in service(path,"publish",task,**request)
                    stale=task,request
                seen=service(path,"observe",task)
                assert "refused" not in seen,seen
                if rev==3:
                    assert seen==service(path,"observe",task)
                answers=[p for p, in db.execute("SELECT packet FROM answers WHERE task=%s ORDER BY seq",
                                               (task,))]
                history[task]=[moves,answers,ticket,seen]
                emit(arm,f"observed{task}",seen)
                if not wave and arm=="enginekeep":
                    print("READER",task,seen["body"]["claims"])
            assert service(path,"pending")==[]
        for task,ticket,proof,output in db.execute("TABLE archive"):
            seen=history[task][-1]
            assert ticket==history[task][2] and digest(proof)==ticket["body"]["proof"]
            assert digest(output)==ticket["body"]["files"]
            assert observe(output,formats)==read(seen,grant["body"]["observer"])["claims"]
            if "sql" in formats:
                assert dict(db.execute("SELECT metric,possible FROM reader WHERE task=%s",
                                       (task,)).fetchall())==proof["claims"]
        if not wave and arm=="enginekeep":
            for action in ("v2-rules","v2-explain","v2-changes"):
                info=call("recipient",[str(HOME/"base/bin/reporting-engine"),action,str(path)],{})
                assert len(info)==(3 if action=="v2-changes" else len(history)),info
                if action=="v2-explain":
                    assert all(e["observed"] for e in info)
                    disputed,=[e for e in info if e["status"]=="disputed"]
                    assert disputed["witnesses"]["total"]["byValue"].keys()=={"0","1","2"}
                    assert any(e["status"]=="retired" for e in info)
                    print("REVIEW competing totals",disputed["witnesses"]["total"])
                print("REVIEW",action,len(info))
        heads=sorted(k for k, in db.execute("SELECT task FROM current_report"))
        ledger=dict(grant=grant,pages=pages,history=history,seed=seed,wave=wave,medium=medium,
                    start=start,condition=condition,heads=heads,seconds=round(monotonic()-started,2))
        emit(arm,"ledger",ledger)
        return audit(ledger)
    finally:
        emit(arm,"prefix",dict(delivered=db.execute("SELECT task,ticket FROM archive").fetchall(),
             receipts=db.execute("TABLE observed").fetchall(),reads=db.execute("TABLE answers").fetchall()))
        db.close()


if __name__=="__main__":
    wave,seed,medium,start,condition=sys.argv[1:]
    wave,seed=int(wave),int(digest([seed,medium,start])[:16],16)
    print("INCIDENT",wave,seed,medium,start,condition)
    results,media={},{}
    for arm in ("enginekeep","enginereset","rivalkeep","rivalreset"):
        try:
            results[arm]=run(arm,wave,seed,medium,start,condition,media)
            print("SUMMARY",arm,json.dumps(results[arm],separators=(",",":")))
        except Exception:
            traceback.print_exc()
    assert len(results)==4
    assert len({m["sources"] for m in results.values()})==1
