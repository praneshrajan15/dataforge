"""Consumer-side process. No worker, publisher or oracle imports."""

import base64
import csv
import io
import json
import re
import sys

import openpyxl
import psycopg


def inspect(conn, day, kind, artifact):
    if kind == "sql":
        pairs = conn.execute(artifact).fetchall()
    elif kind == "xlsx":
        raw = base64.b64decode(artifact)
        saved = openpyxl.load_workbook(io.BytesIO(raw))
        cells = list(saved.worksheets[1].values)[1:]
        if not all(isinstance(f,str) and re.match(r"^=ROUND\(",f) and "!" in f
                   and "*(1-" in f for _,f in cells):
            raise AssertionError("fixed cell")
        cached = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        pairs = list(cached.worksheets[1].values)[1:]
    else:
        header,*records = csv.reader(io.StringIO(base64.b64decode(artifact).decode()))
        assert header == ["series","period","value"] and all(p == day for _,p,_ in records)
        pairs = [(k,int(v)) for k,_,v in records]
    assert pairs and len(pairs) == len(dict(pairs))
    return dict(pairs)


def snapshot(conn):
    result = {}
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for view, columns in (("history","moment"),("dashboard","0")):
            records = conn.execute(
                f"SELECT day::text,revision,recipient,{columns},seal,artifact FROM {view}").fetchall()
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
        print(json.dumps(snapshot(db)), flush=True)
