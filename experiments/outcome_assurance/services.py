"""Isolated reader adapters. Only recipients and independent observers have signing keys."""

import base64
import csv
import io
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import openpyxl
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb

from dataforge.reports.assurance.protocol import (
    authentic,
    authority,
    connection,
    fence,
    live,
    must,
    page,
    read_formats,
    retrieve,
    sha,
    sign,
)


def book(values):
    wb = openpyxl.Workbook()
    wb.active.title = "Bounds"
    wb.active.append(["name","low","high"])
    results = wb.create_sheet("Decision")
    results.append(["name","lower","upper","certain"])
    for i,(key,(lo,hi)) in enumerate(sorted(values.items()),2):
        wb.active.append([key,lo,hi])
        results.append([key,f"=Bounds!B{i}",f"=Bounds!C{i}",f"=IF(B{i}=C{i},1,0)"])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"report.xlsx"
        wb.save(path)
        subprocess.run(["/usr/bin/python3","/tmp/assurance/calculate.py",str(path)],
                       check=True,timeout=25)
        return base64.b64encode(path.read_bytes()).decode()


def render(formats,result):
    cells = result["bounds"]
    files = {}
    for fmt in formats:
        if fmt=="xlsx":
            files[fmt] = book(cells)
        elif fmt=="csv":
            files[fmt] = "unit,lower,upper\n"+"".join(
                f"{u},{a},{b}\n" for u,(a,b) in sorted(cells.items()))
        else:
            files[fmt] = sorted([[u,*v] for u,v in cells.items()])
    return files


def inspect(files,bounds):
    for kind,body in files.items():
        if kind=="xlsx":
            raw = base64.b64decode(body)
            actual = openpyxl.load_workbook(io.BytesIO(raw),data_only=True)
            saved = openpyxl.load_workbook(io.BytesIO(raw))
            must(all(all(cell.data_type=="f" for cell in row[1:])
                     for row in list(saved["Decision"].rows)[1:]),"formula identity")
            rows = list(actual["Decision"].values)[1:]
            must(all(flag==int(lo==hi) for _,lo,hi,flag in rows),"uncertainty preserved")
            pairs = [(k,[lo,hi]) for k,lo,hi,_ in rows]
        elif kind=="csv":
            pairs = [(r["unit"],[int(r["lower"]),int(r["upper"])])
                     for r in csv.DictReader(io.StringIO(body))]
        else:
            pairs = [(k,[lo,hi]) for k,lo,hi in body]
        must(dict(pairs)==bounds and len(pairs)==len(bounds),"reader values")


def lineage(db,grant,rev,source):
    mark = authentic(db.execute("SELECT checkpoint FROM control").fetchone()[0],grant["publisher"])
    nav = page(db,grant["root"],grant)
    if nav["kind"]=="catalog":
        nav = retrieve(db,grant,nav["distribution"])
    must(mark["digest"]==sha(nav) and len(nav["history"])==mark["count"],"source head")
    event = retrieve(db,grant,nav["history"][rev-1])
    must(sha(event)==source and event["rev"]==rev,"stale request")
    read_formats(db,grant,event)
    if "lookup" in event:
        supplement = retrieve(db,grant,event["lookup"])
        must(supplement["until"]>live(db,grant,["lookup"]),"expired assignment")
    return event,mark["count"]


def release(db,rev,token):
    count = db.execute("DELETE FROM leases WHERE revision=%s AND owner=current_user "
                       "AND token=%s",(rev,token)).rowcount
    must(count==1,"lease ownership")
    db.execute("INSERT INTO lease_history VALUES(%s,%s,tick(),'release')",(rev,token))


def reserve(db,grant,rev):
    with db.transaction():
        now = fence(db,grant,rev,"pause")
        active = db.execute("SELECT token,until_tick FROM leases WHERE revision=%s",(rev,)).fetchone()
        if active:
            if active[1]>now:
                return None
            # Expired ownership can never authorize a commit.
            live(db,grant,["resume","recover"])
            release(db,rev,active[0])
        token = uuid4().hex
        db.execute("INSERT INTO leases VALUES(%s,current_user,%s,%s)",(rev,token,now+4))
        db.execute("INSERT INTO lease_history VALUES(%s,%s,tick(),'pause')",(rev,token))
        return token


def consume(db,grant,key,row):
    rev,source,result,_,_,digest = row
    must(digest==sha(grant),"mandate substitution")
    event,head = lineage(db,grant,rev,source)
    files = render(grant["formats"],result)
    inspect(files,result["bounds"])
    token = None
    if not grant["pinned"]:
        token = reserve(db,grant,rev)
        if not token:
            return
    with db.transaction():
        now = fence(db,grant,rev,"publish")
        event,head = lineage(db,grant,rev,source)
        if rev < head or now > event["at"]+grant["sla"]:
            live(db,grant,["recover"])
        if event["withdraws"]:
            live(db,grant,["withdraw"])
        if token:
            live(db,grant,["resume"])
            must(db.execute("SELECT 1 FROM leases WHERE revision=%s AND token=%s AND "
                            "until_tick>tick() AND owner=current_user",(rev,token)).fetchone(),
                 "active exclusive fence")
        if db.execute("SELECT 1 FROM editions WHERE revision=%s",(rev,)).fetchone():
            if token:
                release(db,rev,token)
            return
        db.execute("INSERT INTO editions VALUES (%s,%s,%s)",(rev,Jsonb(result),Jsonb(files)))
        for name,(lo,hi) in result["bounds"].items():
            db.execute("INSERT INTO rendered VALUES(%s,%s,%s,%s)",(rev,name,lo,hi))
        db.execute("INSERT INTO assessments VALUES(%s,%s)",(rev,Jsonb(result["impact"])))
        readers = ["archive","decision"]
        if rev==head:
            db.execute("INSERT INTO board VALUES(true,%s,%s) ON CONFLICT(singleton) "
                       "DO UPDATE SET revision=excluded.revision,payload=excluded.payload "
                       "WHERE board.revision < excluded.revision",(rev,Jsonb(result)))
            readers.append("dashboard")
        last = db.execute("SELECT packet FROM receipts ORDER BY ordinal DESC LIMIT 1").fetchone()
        previous = sha(last[0]) if last else ""
        for audience in readers:
            signed = sign(key,{"revision":rev,"reader":audience,"at":now,
                               "mandate":digest,"source":source,"previous":previous,
                               "value":sha(result),"files":sha(files)})
            db.execute("INSERT INTO receipts(revision,reader,packet,payload) VALUES (%s,%s,%s,%s)",
                       (rev,audience,Jsonb(signed),Jsonb(result)))
            previous = sha(signed)
        if token:
            release(db,rev,token)


def observe(root,grant,key):
    # A transaction snapshot represents one independent read. A stale head
    # or changing version is a visible verification failure.
    with connection(root) as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        rows = db.execute("SELECT revision,reader,r.packet FROM receipts r LEFT JOIN witnessed w "
                          "USING(revision,reader) WHERE w.packet IS NULL ORDER BY ordinal").fetchall()
        for rev,kind,ticket in rows:
            receipt = authentic(ticket,grant["receiver"])
            result,files = db.execute("SELECT payload,artifacts FROM editions WHERE revision=%s",
                                      (rev,)).fetchone()
            must(receipt["files"]==sha(files) and set(files)==set(grant["formats"]),"artifacts")
            if kind=="archive":
                inspect(files,result["bounds"])
                physical = db.execute("SELECT successor,lo,hi FROM rendered WHERE revision=%s",
                                      (rev,)).fetchall()
                must({n:[a,b] for n,a,b in physical}==result["bounds"],"fresh SQL read")
            elif kind=="dashboard":
                must(db.execute("SELECT revision,payload FROM dashboard").fetchone()==(rev,result),
                     "stale presentation")
            elif kind=="decision":
                must(db.execute("SELECT decisions FROM assessments WHERE revision=%s",
                                (rev,)).fetchone()==(result["impact"],),"decision ledger")
            must(receipt["value"]==sha(result),"incorrect recipient")
            proof = sign(key,{"ticket":sha(ticket),"at":db.execute("SELECT tick()").fetchone()[0],
                              "value":sha(result)})
            db.execute("INSERT INTO witnessed VALUES(%s,%s,%s)",(rev,kind,Jsonb(proof)))


def serve(root,role):
    key = Ed25519PrivateKey.from_private_bytes(Path("key").read_bytes())
    with connection(root) as db:
        grant = authority(db)
        while True:
            if role=="recipient":
                queue = db.execute("SELECT r.* FROM requests r LEFT JOIN editions e USING(revision) "
                                   "LEFT JOIN holds h USING(revision) WHERE e.payload IS NULL "
                                   "AND h.reason IS NULL ORDER BY revision DESC").fetchall()
                for row in queue:
                    consume(db,grant,key,row)
            elif db.execute("SELECT 1 FROM receipts LEFT JOIN witnessed w USING(revision,reader) "
                            "WHERE w.packet IS NULL").fetchone():
                observe(root,grant,key)
            time.sleep(.08)


if __name__=="__main__":
    serve(Path(sys.argv[1]),sys.argv[2])
