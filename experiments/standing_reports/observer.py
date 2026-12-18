"""Consumer-side process. No worker, publisher or oracle imports."""

import base64
import csv
import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import openpyxl
import psycopg


def inspect(conn, day, kind, artifact):
    if kind == "sql":
        pairs = conn.execute(artifact).fetchall()
    elif kind == "xlsx":
        raw = base64.b64decode(artifact)
        saved = openpyxl.load_workbook(io.BytesIO(raw))
        cells = list(saved.worksheets[1].values)[1:]
        headers = [c.value for c in saved.worksheets[0][1]]
        factor = r"\*[A-Za-z]+![A-Z]+[0-9]+\+" if "pending" in headers else r"\*\(1-"
        if not all(isinstance(f,str) and re.match(r"^=ROUND\(",f) and "!" in f
                   and re.search(factor,f.replace("'", "").replace("$","")) for _,f in cells):
            raise AssertionError("fixed cell")
        cached = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        pairs = list(cached.worksheets[1].values)[1:]
    else:
        header,*records = csv.reader(io.StringIO(base64.b64decode(artifact).decode()))
        assert header == ["series","period","value"] and all(p == day for _,p,_ in records)
        pairs = [(k,int(v)) for k,_,v in records]
    assert pairs and len(pairs) == len(dict(pairs))
    return dict(pairs)


def perturb(conn):
    """Independently test every formula after changing inputs on retained copies."""
    with tempfile.TemporaryDirectory() as tmp:
        copies = {}
        results = conn.execute("SELECT day,revision,artifact FROM history WHERE recipient='xlsx'")
        for day,rev,body in results:
            book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(body)))
            source = book.worksheets[0]
            fields = [c.value for c in source[1]]
            col = fields.index("amendment") + 1
            old = inspect(conn,str(day),"xlsx",body)
            changes = {}
            for idx in range(2,source.max_row+1):
                delta = 2 * idx + rev
                source.cell(idx,col).value += delta
                key = source.cell(idx,fields.index("account")+1).value
                changes[key] = old[key]+delta
            location = Path(tmp)/f"{day}-{rev}.xlsx"
            book.save(location)
            copies[location] = changes
        if copies:
            subprocess.run(["/usr/bin/python3", "/tmp/standing/calculate.py", *map(str,copies)],
                           check=True,timeout=65)
        for path,expected in copies.items():
            book = openpyxl.load_workbook(path,data_only=True)
            assert dict(list(book.worksheets[1].values)[1:]) == expected
        return len(copies)


def snapshot(conn):
    result = {}
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for view, columns in (("history","moment"),("dashboard","0")):
            records = conn.execute(
                f"SELECT day::text,revision,recipient,{columns},seal,artifact FROM {view} " +
                ("ORDER BY seq" if view == "history" else "")).fetchall()
            result[view] = [[d,v,k,t,s,inspect(conn,d,k,raw)] for d,v,k,t,s,raw in records]
        result["obligations"] = conn.execute(
            "SELECT day::text,revision,recipient,due,state,fact FROM obligations").fetchall()
        result["accepted"] = conn.execute(
            "SELECT day::text,revision,recipient,accepted,seal FROM receipts").fetchall()
        result["observed"] = conn.execute(
            "SELECT day::text,revision,recipient,observed,seal,result FROM observations").fetchall()
        result["attempts"] = conn.execute(
            "SELECT day::text,revision,moment,event FROM attempts ORDER BY seq").fetchall()
        result["pauses"] = conn.execute("SELECT day::text,owner FROM pauses").fetchall()
        result["grants"] = conn.execute("SELECT count(*) FROM activation").fetchone()[0]
        result["spent"] = conn.execute("SELECT sum(cost) FROM reservations").fetchone()[0]
    return result


with psycopg.connect(host="/tmp/standing/socket", dbname=sys.argv[1],autocommit=True) as db:
    for line in sys.stdin:
        print(json.dumps(perturb(db) if line.strip()=="perturb" else snapshot(db)), flush=True)
