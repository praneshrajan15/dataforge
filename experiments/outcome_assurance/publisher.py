"""Artificial corporate events. No production names, keys, URLs or input records."""

import base64
import io
import random
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from openpyxl import Workbook
from psycopg.types.json import Jsonb

from dataforge.reports.assurance.protocol import sha, sign

TIMES = [1,11,21,31,41,51,61,71]
DICTIONARIES = [
    {"part":["component","id"],"units":["amount","units"],"supplement":["credit","units"],
     "settled":["flag","settled"],"override":["analyst","units"]},
    {"item":["component","id"],"amount_cents":["amount","cents"],
     "credit_cents":["credit","cents"],"not_settled":["flag","pending"],
     "adjustment":["analyst","units"]},
]


class Issuer:
    def __init__(self, seed, formats, supplied, practice):
        rng = random.Random(seed)
        self.owner,self.publisher,self.receiver,self.witness = [
            Ed25519PrivateKey.generate() for _ in range(4)]
        self.names = rng.sample(["north","east","west","south","centre"],2)
        self.low = 54 if practice else rng.randrange(48,58)
        self.high = 36 if practice else rng.randrange(25,43)
        self.pool = 10 if practice else rng.randrange(8,14)
        self.keys = [f"k{rng.getrandbits(40)}" for _ in range(4)]
        self.order = list(range(4))
        rng.shuffle(self.order)
        self.formats = formats
        self.supplied = supplied
        self.practice = practice
        self.business = "2025-07-01"
        self.prior = [
            {"edition":"issued","entity":self.names[0],"threshold":self.low-4,
             "id":"continuity","outcome":True},
            {"edition":"issued","entity":self.names[0],"threshold":self.low+6,
             "id":"review","outcome":True},
            {"edition":"issued","entity":self.names[1],"threshold":self.high+4,
             "id":"allocation","outcome":False}]

    def install(self,db):
        root = "https://bureau.invalid/" + ("material" if self.supplied else "index")
        grant = {"installation":db.info.dbname,"type":"synthetic-v2","parent":"parent",
                 "successors":self.names,"effective":self.business,"definition":"allocate",
                 "schedule":TIMES,"sla":8,"limit":8,"prior":"issued","prior_hash":sha(self.prior),"opens":-1,"expires":100,
                 "root":root,"formats":self.formats,"dictionaries":DICTIONARIES,
                 "audit_until":150,"rights":["audit","read","retain","publish","calculate","activate","recover",
                           "withdraw","lookup","pause","resume"],"pinned":self.supplied}
        for role in ("publisher","receiver","witness"):
            grant[role] = getattr(self,role).public_key().public_bytes_raw().hex()
        db.execute("INSERT INTO authority VALUES (%s,%s)",
                   (self.owner.public_key().public_bytes_raw().hex(),Jsonb(sign(self.owner,grant))))
        db.execute("INSERT INTO control VALUES(NULL,NULL,false)")
        return Publication(db,self,grant)


class Publication:
    def __init__(self,db,issuer,grant):
        self.db,self.issuer,self.grant = db,issuer,grant
        self.history = []
        self.index()

    def put(self,doc,url=None):
        url = url or "https://bureau.invalid/"+uuid4().hex
        doc.update(url=url,installation=self.grant["installation"])
        self.db.execute("INSERT INTO pages VALUES(%s,%s) ON CONFLICT(url) DO UPDATE "
                        "SET packet=excluded.packet",(url,Jsonb(sign(self.issuer.publisher,doc))))
        return {"url":url,"digest":sha(doc)}

    def index(self):
        root = self.grant["root"]
        bundle = self.put({"kind":"bundle","history":self.history},
                          root if self.issuer.supplied else root+"/events")
        if not self.issuer.supplied:
            self.put({"kind":"catalog","distribution":bundle},root)
        head = {"installation":self.grant["installation"],"count":len(self.history),
                "digest":bundle["digest"]}
        self.db.execute("UPDATE control SET checkpoint=%s",
                        (Jsonb(sign(self.issuer.publisher,head)),))

    def issue(self,rev):
        o = self.issuer
        a,b = o.names
        x,y,p,q = o.keys
        # A protected analyst adjustment changes independently of mapping corrections.
        manual = 3 if rev >= 4 else 1
        rows = [[x,o.low-3,2,0,manual],[y,o.high,2,1,0],[p,o.pool-2,0,1,0],[q,2,0,0,0]]
        if rev == 8:
            rows[1][1] += 3
        inverted = not o.practice and rev in (3,4,6,7,8)
        dictionary = DICTIONARIES[int(inverted)]
        fields = list(dictionary)
        if inverted:
            rows = [[k,n*100,c*100,1-u,m] for k,n,c,u,m in rows]
        order = o.order if not o.practice else range(4)
        physical = [rows[i] for i in order]
        sources = {}
        for kind in o.formats:
            if kind == "sql":
                for i,row in enumerate(physical):
                    self.db.execute("INSERT INTO source_rows VALUES(%s,%s,%s)",(rev,i,Jsonb(row)))
                sources[kind] = {"fields":fields,"data":sha(physical)}
            elif kind == "csv":
                sources[kind] = "\n".join(",".join(map(str,r)) for r in [fields,*physical])
            else:
                book = Workbook()
                book.active.title = "Components"
                for row in [fields,*physical]:
                    book.active.append(row)
                buf = io.BytesIO()
                book.save(buf)
                sources[kind] = base64.b64encode(buf.getvalue()).decode()
        route = [a] if rev == 1 else [b]
        if rev in (2,6,7,8):
            route = [a,b]
        options = {x:[a],y:[b],p:route,q:route}
        # The two disputed records move together. A split allocation would
        # violate the signed allocation constraints below.
        event = {"rev":rev,"from":"parent","as_of":o.business,"definition":"allocate",
                 "at":TIMES[rev-1],"previous":self.history[-1]["digest"] if self.history else "",
                 "options":options,"bounds":{},"together":[p,q],"dictionary":dictionary,
                 "sources":sources,"prior":o.prior,"withdraws":3 if rev==6 else None}
        if rev == 6:
            event["withdrawn_digest"] = self.history[2]["digest"]
        if rev >= 7:
            event["lookup"] = self.put({"rev":rev,"as_of":o.business,"until":95,
                                         "assignment":{p:b,q:b}})
        self.history.append(self.put(event))
        self.index()
