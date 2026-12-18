"""Post-trial reconciliation. Import only the frozen publisher from the earlier experiment."""

import base64
import csv
import hashlib
import io
import json
import sqlite3
import tempfile
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from openpyxl import load_workbook
from publisher import Publisher, history

SCORED = "dbe921ca86c93fc4dd424fdc5dcceb8afb1f0f78"
GROUPS = {"sql","csv","xlsx","linked"}


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def original(artifact, kind, day):
    if kind == "sql":
        # Evaluate the original SELECT on its issued fixtures independently.
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("create table parts(branch,district,period,voucher,proceeds,receipts)")
            conn.execute("create table terms(branch,district,period,voucher,retention,"
                         "reserve,credit,override)")
            for k,a,b,c,m in artifact["data"]:
                conn.execute("insert into parts values(?,?,?,?,?,?)",(k,k,day,k,a,a))
                conn.execute("insert into terms values(?,?,?,?,?,?,?,?)",(k,k,day,k,b,b,c,m))
            return dict(conn.execute(artifact["query"]).fetchall())
        finally:
            conn.close()
    if kind == "csv":
        return {row["district"]:int(row["payable"])
                for row in csv.DictReader(io.StringIO(artifact)) if row["asof"] == day}
    book = load_workbook(io.BytesIO(base64.b64decode(artifact)))
    columns,*items = list(book.worksheets[0].values)
    prices = {}
    for item in items:
        row = dict(zip(columns,item,strict=True))
        assert row["period"] == day
        prices[row["account"]] = (row["receipts"] + row["credit"] + row["amendment"]
                                  - (row["reserve"] if day >= "2025-07-01" else 0))
    return prices


def project(parts, terms, day):
    """Different implementation of the two dated rules against the published distributions."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute("create table part(k,p,v,cents integer)")
        db.execute("create table term(k,p,v,cut integer,extra integer,open integer,other integer)")
        for row in csv.DictReader(io.StringIO(parts)):
            label, = [c for c in row if c.endswith(("_cents","_units"))]
            scale = 100 if label.endswith("_units") else 1
            db.execute("insert into part values(?,?,?,?)",
                       (row["branch"],row["asof"],row["voucher"],scale*int(row[label])))
        for row in csv.DictReader(io.StringIO(terms)):
            flag = int(row["pending"]) if "pending" in row else 1-int(row["settled"])
            db.execute("insert into term values(?,?,?,?,?,?,?)",
                       (row["district"],row["period"],row["event"],int(row["retention"]),
                        int(row["allowance"]),flag,int(row["override"])))
        values = db.execute("""
            with totals as (select k,p,v,sum(cents) as amount from part group by k,p,v)
            select k,cast((amount+50)/100 as integer)+open*extra+other
                   -case when p>='2025-07-01' then cut else 0 end
            from totals join term using(k,p,v) where p=?""",(day,)).fetchall()
        assert len(values) == len(dict(values)) == 4
        return dict(values)
    finally:
        db.close()


def documents(folder, publisher):
    present = {}
    key = Ed25519PublicKey.from_public_bytes(publisher.author.public_key().public_bytes_raw())
    for path in (folder/"web").iterdir():
        packet = json.loads(path.read_bytes())
        doc = packet["body"]
        if doc["kind"] not in {"report","release","observations","ledger","template"}:
            continue
        wire = json.dumps(doc,sort_keys=True,separators=(",",":")).encode()
        key.verify(bytes.fromhex(packet["signature"]),wire)
        assert sha(doc["url"].encode()) == path.name
        present[doc["url"]] = (doc,sha(wire))
    return present


def reconstruct(group, seed, supplied, folder):
    readers = ["sql","xlsx","csv"] if group == "linked" else [group]
    (folder/"web").mkdir()
    # Only use the publisher's public distributions below. No access to internal truth rows.
    source = sha((seed+group+str(supplied)).encode())
    publisher = Publisher(folder,readers,supplied,history(source,readers,False))
    for counter,tick in enumerate([1,6,11,16,21,26,41,51,54,61,71,74,81,91,96],1):
        publisher.advance(tick,counter)
    dataset = documents(folder,publisher)
    releases = {(d["day"],d["version"]):d for d,_ in dataset.values() if d["kind"]=="release"}
    expected, changes = {}, Counter()
    for i in range(10):
        day = str(date(2025,6,29)+timedelta(days=i))
        first = None
        for version in ([1,2] if i < 3 else [1]):
            notice = releases[day,version]["content"]
            links = notice["links"]
            missing = set(links)-set(dataset)
            assert all(dataset[url][1] == links[url] for url in links if url not in missing)
            assert len(missing) == int(i == 8)
            assert (notice["definition"] == "revised") == (i == 6)
            rows = None
            if i not in (6,8):
                public = {(dataset[l][0]["kind"],dataset[l][0]["reader"]):dataset[l][0]["content"]
                          for l in links}
                rows = project(public["observations",None],public["ledger",None],day)
                for reader in readers:
                    issued = original(public["report",reader],reader,day)
                    assert issued.keys() == rows.keys() and issued["bay"] == rows["bay"]
                if i < 3 and version == 1:
                    first = rows
                    changes["primary"] += 1
                    count = sum(issued[k] != rows[k] for k in rows)
                    assert 0 < count < len(rows)
                    changes["changed_keys"] += count
                    changes["preserved_keys"] += len(rows)-count
                    print("PRIMARY",group,supplied,day,issued,rows)
                if version == 2:
                    assert rows != first and rows["bay"] == first["bay"]
                    changes["refresh"] += 1
            due = 6+10*i+5*(version-1)
            accepted = {3:41,5:54,7:74}.get(i,due-5) if rows is not None else None
            for reader in readers:
                expected[day,version,reader] = due,accepted,rows
    return expected,changes


def audit(view, expected):
    assert view["rechecked"] == 11 and view["gaps"] == []
    receipts,editions,score = set(),{},Counter()
    for item in view["outcomes"]:
        key = item["day"],item["revision"],item["reader"]
        assert key not in receipts
        receipts.add(key)
        due,accepted,values = expected[key]
        assert (item["due"],item["accepted"],item["values"]) == (due,accepted,values)
        assert item["observed"] == accepted
        assert item["overdue"] == max(0,(96 if accepted is None else accepted)-due)
        if values is None:
            assert item["state"] == "hold" and item["fact"] and item["seal"] is None
            score["held"] += 1
        else:
            assert item["state"] == "verified" and len(item["seal"]) == 64
            assert editions.setdefault(key[:2],item["seal"]) == item["seal"]
            score["late" if accepted > due else "on_time"] += 1
    assert receipts == set(expected) and len(set(editions.values())) == 11
    return score


def main():
    entries = [json.loads(line) for line in Path(__file__).with_name("receipts.jsonl")
               .read_text().splitlines()]
    by_case = {(d["group"],d["installation"]):d for d in entries}
    assert len(entries) == len(by_case) == 16
    totals,work = [Counter(),Counter()],Counter()
    for group in sorted(GROUPS):
        for base in [0,2]:
            seed = by_case[group,"trial"+str(base)]["seed"]
            with tempfile.TemporaryDirectory() as tmp:
                expected,changes = reconstruct(group,seed,base==0,Path(tmp))
            work.update(changes)
            for arm in [0,1]:
                item = by_case[group,"trial"+str(base+arm)]
                assert item["git"] == SCORED and item["run"] == 49975041483
                assert item["seed"] == seed and sha(seed.encode()) == item["commitment"]
                totals[arm].update(audit(item["view"],expected))
    print("WORK",work,"SEARCH",totals[0],"PROJECTION",totals[1])
    assert work["primary"] == work["refresh"] == 24
    assert totals[0] == totals[1] == Counter(on_time=120,late=12,held=24)


if __name__ == "__main__":
    main()
