"""Separate scheduled SQL rebuild. Shares only the environment and document protocol."""

import base64
import csv
import io
import sys
import time
from pathlib import Path

import openpyxl
from psycopg.types.json import Jsonb

from dataforge.reports.assurance.protocol import (
    authentic,
    authority,
    connection,
    live,
    must,
    page,
    retrieve,
    sha,
)


def ingest(db, grant, event):
    dictionary = event["dictionary"]
    must(dictionary in grant["dictionaries"] and event["from"] == grant["parent"]
         and event["definition"] == grant["definition"] and grant["effective"] == event["as_of"]
         and sha(event["prior"]) == grant["prior_hash"],"approved semantics")
    tables = []
    for kind in grant["formats"]:
        data = event["sources"][kind]
        if kind == "sql":
            names = data["fields"]
            lines = [r[0] for r in db.execute("SELECT cells FROM source_rows "
                                              "WHERE revision=%s ORDER BY ordinal",(event["rev"],))]
            must(sha(lines) == data["data"],"snapshot")
        elif kind == "csv":
            names,*lines = csv.reader(io.StringIO(data))
        else:
            sheet = openpyxl.load_workbook(io.BytesIO(base64.b64decode(data)),read_only=True)
            names,*lines = sheet["Components"].values
            sheet.close()
        must(len(names) == len(set(names)) == 5 and set(names)==set(dictionary),"schema")
        facts = {}
        for line in lines:
            row = {}
            for field,number in zip(names,line,strict=True):
                role,unit = dictionary[field]
                if role != "component":
                    number = int(number)
                    if unit == "cents":
                        must(number%100 == 0,"exact scale")
                        number //= 100
                    if unit == "pending":
                        number = 1-number
                row[role] = number
            key = row["component"]
            must(key not in facts and row["flag"] in (0,1),"canonical key")
            facts[key] = (row["amount"],row["credit"],row["flag"],row["analyst"])
        tables.append(facts)
    must(tables and all(facts==t for t in tables) and set(facts)==set(event["options"]),
         "reconciled feeds")
    return facts


def rebuild(db, grant, event):
    facts = ingest(db,grant,event)
    rev = event["rev"]
    routes = event["options"].copy()
    if "lookup" in event:
        record = retrieve(db,grant,event["lookup"])
        must(record["until"] > live(db,grant,["lookup"]) and record["rev"] == rev
             and record["as_of"] == grant["effective"],"permitted observation")
        for key,dest in record["assignment"].items():
            must(dest in routes[key],"confirmed relationship")
            routes[key] = [dest]
    for key,(amount,credit,flag,analyst) in facts.items():
        db.execute("INSERT INTO versions VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                   "ON CONFLICT DO NOTHING",(rev,event["as_of"],event["at"],key,
                                             amount,credit,flag,analyst,routes[key]))
    # Effective date stays fixed as publication time advances. Enforce the common
    # successor across the transferred components in this maintained projection.
    rows = db.execute("""
        WITH places AS (SELECT unnest(%s::text[]) AS candidate),
        allowed AS (SELECT candidate FROM places WHERE NOT EXISTS
          (SELECT 1 FROM versions WHERE seq=%s AND item=ANY(%s) AND NOT candidate=ANY(targets))),
        allocated AS (
          SELECT candidate, CASE WHEN item=ANY(%s) THEN candidate ELSE targets[1] END AS unit,
                 amount+CASE WHEN flag=0 THEN credit ELSE 0 END+analyst AS price
          FROM allowed CROSS JOIN versions WHERE seq=%s AND effective=%s AND known=%s),
        totals AS (SELECT candidate,unit,sum(price) AS quantity FROM allocated GROUP BY 1,2)
        SELECT unit,min(quantity),max(quantity),min(sum_all),max(sum_all)
        FROM totals JOIN (SELECT candidate,sum(quantity) AS sum_all FROM totals GROUP BY 1) s
        USING(candidate) GROUP BY unit""",
        (grant["successors"],rev,event["together"],event["together"],rev,
         event["as_of"],event["at"])).fetchall()
    must(len(rows)==2 and all(r[3] == r[4] for r in rows),"allocation feasibility")
    limits = {k:[int(lo),int(hi)] for k,lo,hi,*_ in rows}
    decisions = {}
    for case in event["prior"]:
        low,high = limits[case["entity"]]
        cutoff = case["threshold"]
        if low < cutoff <= high:
            state = "uncertain"
        else:
            state = "unchanged" if (low >= cutoff)==case["outcome"] else "changed"
        decisions[case["id"]] = state
    return {"bounds":limits,"impact":decisions,"total":int(rows[0][3]),
            "exact":{k:v for k,(v,w) in limits.items() if v == w}}


def run(root,action):
    with connection(root) as db:
        grant = authority(db)
        if action=="activate":
            live(db,grant,["activate"])
            must(not db.execute("SELECT 1 FROM source_rows").fetchone(),"empty install")
            db.execute("INSERT INTO activated VALUES(true,%s)",(sha(grant),))
            return
        must(db.execute("SELECT digest FROM activated").fetchone() == (sha(grant),),"authority")
        db.execute("""CREATE TEMP TABLE versions(seq int,effective date,known int,item text,
                   amount int,credit int,flag int,analyst int,targets text[],PRIMARY KEY(seq,item))""")
        while True:
            with db.transaction():
                db.execute("SELECT pg_advisory_xact_lock(3501)")
                now = live(db,grant,["read","retain","publish","calculate"])
                header = authentic(db.execute("SELECT checkpoint FROM control").fetchone()[0],
                                   grant["publisher"])
                catalog = page(db,grant["root"],grant)
                if "distribution" in catalog:
                    catalog = retrieve(db,grant,catalog["distribution"])
                links = catalog["history"]
                must(header["digest"] == sha(catalog) and header["count"] == len(links)
                     and len(links) <= grant["limit"], "publisher coverage")
                db.execute("INSERT INTO reconciled SELECT revision,reader FROM witnessed "
                           "ON CONFLICT DO NOTHING")
                for n,ref in enumerate(links,1):
                    if db.execute("SELECT 1 FROM requests WHERE revision=%s UNION ALL "
                                  "SELECT 1 FROM holds WHERE revision=%s",(n,n)).fetchone():
                        continue
                    event = retrieve(db,grant,ref)
                    must(event["rev"] == n and event["previous"] ==
                         (links[n-2]["digest"] if n>1 else ""),"history")
                    if n<len(links) or event["at"]+grant["sla"] < now:
                        live(db,grant,["recover"])
                    if event["withdraws"]:
                        live(db,grant,["withdraw"])
                        target = event["withdraws"]
                        must(0 < target < n and links[target-1]["digest"] ==
                             event["withdrawn_digest"],"withdrawal provenance")
                    if not grant["pinned"]:
                        live(db,grant,["pause","resume"])
                    result = rebuild(db,grant,event)
                    db.execute("INSERT INTO requests VALUES(%s,%s,%s,%s,%s,%s) "
                               "ON CONFLICT DO NOTHING",(n,sha(event),Jsonb(result),
                                                        Jsonb({"as_of":now}),now,sha(grant)))
            if action=="once":
                return
            time.sleep(.18)


if __name__ == "__main__":
    run(Path(sys.argv[1]),sys.argv[2])
