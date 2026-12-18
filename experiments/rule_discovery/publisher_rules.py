"""Synthetic histories and signed publications. No worker or verifier imports."""
import base64
import csv
import io
import random
from datetime import date, timedelta

import openpyxl
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb
from reporting_engine.ports import ORIGIN, digest, sign

CALENDAR = [1,11,21,26,41,51,61,71,81]


def tables(fields,scales,raw,old):
    grid = [list(fields.values())+(["reported"] if old else [])]
    for row in raw:
        line = [str(row[k]*scales.get(k,1)) for k in fields]
        if old:
            line.append(str(row["reported"]))
        grid.append(line)
    return grid


def make_data(rng,cutoff,factor,waiver,revision):
    def make(day,lag,amount,charge,flag):
        return {"key":"X"+format(rng.getrandbits(40),"010x"),
                "issued":(cutoff+timedelta(days=day)).isoformat(),
                "settled":(cutoff+timedelta(days=day+lag)).isoformat(),
                "gross":amount,"reserve":charge,"exempt":flag}
    # Posted historical settlements. No history straddles the change.
    old = []
    for past,exempt in [(True,0),(True,1),(False,0),(False,1),(False,0),(False,1)]:
        gross = rng.randint(24,85)
        reserve = rng.randint(2,12)
        row = make(-9 if past else 2,rng.randint(1,4),gross,reserve,exempt)
        posted = gross
        if not past and (not exempt or not waiver):
            posted += reserve*factor
        old.append(dict(row,reported=posted))
    edited = 51+(revision%4)
    live = [make(-3,5,37,7,0),make(-9,2,edited,3,0),make(0,3,22,4,1),
            make(-1,1,40,6,1),make(3,1,30,8,0)]
    rng.shuffle(live)
    return live,old


class Publisher:
    def __init__(self,seed,group,start,condition,prose,practice):
        self.keys = {name:Ed25519PrivateKey.generate()
                     for name in ("owner","publisher","observer","receiver","broker")}
        self.public = {k:v.public_key().public_bytes_raw().hex() for k,v in self.keys.items()}
        self.blind = condition=="bare"
        self.formats = ["sql","csv","xlsx"] if group=="linked" else [group]
        self.docs = {}
        self.versions = {}
        self.answers = {}
        self.private = {}
        self.sources = {}
        self.rng = random.Random(seed)
        self.series = self.ident()
        self.start = start
        self.root = ORIGIN+self.ident()
        self.glossary = {}
        self.feed = []
        self.snapshots = {}
        self.index(0)
        kinds = ["direct","purchase","double","lexical","unavailable","direct"]
        self.rng.shuffle(kinds)
        kinds.insert(4,"withheld")
        kinds.extend(["amended","refresh"])
        self.families = kinds
        # The two direct treatments share all business rows. Their effective clause differs.
        pair = self.rng.getrandbits(128)
        first = self.rng.choice(["issued","settled"])
        direct = [first, "issued" if first=="settled" else "settled"]
        self.history = {}
        refresh = self.rng.getrandbits(128)
        for rev,kind in enumerate(kinds,1):
            at = CALENDAR[rev-1]
            if kind=="withheld":
                self.issue({"withheld":True,"rev":rev,"at":at})
                continue
            rng = (random.Random(pair) if kind=="direct" else
                   random.Random(refresh) if kind in ("amended","refresh") else self.rng)
            day = date(2025,rng.randint(2,11),rng.randint(5,21))
            roles = ["gross","key","exempt","issued","reserve","settled"]
            rng.shuffle(roles)
            fields = {name:f"v{rng.getrandbits(36):09x}" for name in roles}
            scales = {k:rng.choice([1,100]) for k in ("gross","reserve")}
            factor = -1 if practice else rng.choice([-1,1])
            waiver = False if practice else bool(rng.randrange(2))
            live,old = make_data(rng,day,factor,waiver,0 if kind=="direct" else rev)
            if kind=="refresh":
                # Preserve identities and policy. Change an active amount and a protected edit.
                for item in live:
                    if item["issued"]>day.isoformat():
                        item["gross"] += 11
            self.history[rev] = old
            content = prose(rng.randrange(10000),dict(fields),dict(scales),day.isoformat())
            self.glossary.update(content["glossary"])
            basis = direct.pop() if kind=="direct" else rng.choice(["issued","settled"])
            # Neither the sign nor the exception is encoded in prior decision metadata.
            prior = []
            for r in live:
                threshold = r["gross"]+self.rng.randrange(-1,3)
                prior.append({"id":self.ident(),"key":r["key"],"threshold":threshold,
                              "outcome":r["gross"]>=threshold})
            metadata = {"rev":rev,"at":at,"withheld":False,"prior":prior,"menu":[]}
            allowed,required,links,reads = {},[],[],[]

            def fragment(text,needed=False,retired=False,version=rev,stamp=at,
                         refs=links,active=allowed,must=required):
                identifier = self.ident()
                ref = self.store({"id":identifier,"text":text,"rev":version,"use":"report",
                                  "published":stamp,"retain":150,"retired":retired})
                refs.append(ref)
                if not retired:
                    active[identifier] = text
                if needed:
                    must.append(identifier)

            fragment(content["cutoff"],True)
            for text in content["notes"]:
                fragment(text)
            # The same obsolete record accompanies both opposing readings.
            clause = content["first"] if basis=="issued" else content["second"]
            fragment(content["second"],retired=True)
            if kind=="purchase":
                key = self.ident()
                self.answers[rev,key] = clause
                metadata["menu"].append({"id":key,"title":content["title"],"purpose":"report",
                                         "until":at+18,"cost":1,"delay":1})
                reads.append(key)
                required.append(key)
                allowed[key] = clause
            elif kind in ("amended","refresh"):
                labels = ["u"+format(rng.getrandbits(44),"011x") for _ in range(2)]
                for pattern,label in zip(content["define"],labels,strict=True):
                    fragment(pattern.format(label),True)
                fragment(content["instruction"].format(labels[int(basis=="settled")]),True)
            elif kind=="double":
                fragment(content["first"],True)
                fragment(content["second"],True)
                basis = None
            elif kind=="lexical":
                fragment(content["special"],not self.blind)
                basis = None if self.blind else "issued"
            elif kind=="unavailable":
                basis = None
            else:
                fragment(clause,True)
            for title,purpose,until in [("Event date amendment","other",at+9),
                                        ("Official calendar","report",at+1),
                                        ("Telephone directory","report",at+9)]:
                key = self.ident()
                metadata["menu"].append({"id":key,"title":title,"purpose":purpose,
                                         "until":until,"cost":1,"delay":1})
                self.answers[rev,key] = "Contact directory."
            self.rng.shuffle(links)
            self.rng.shuffle(metadata["menu"])
            metadata["fragments"] = links
            grids = {"History":tables(fields,scales,old,True),"Ledger":tables(fields,scales,live,False)}
            metadata["sources"] = self.encode(grids,rev)
            if rev==6:
                metadata.update(withdraws=2,withdrawn=self.feed[1]["digest"])
            self.issue(metadata)
            self.private[rev] = {"rev":rev,"at":at,"prior":prior,"menu":metadata["menu"],
                                "previous":metadata["previous"],"edition":self.feed[-1]["digest"],
                                "fields":fields,"scales":scales,"basis":basis,"factor":factor,
                                "waiver":waiver,"rows":live,"effective":day.isoformat(),
                                "source_ids":allowed,"allowed":list(allowed),"required":required,
                                "reads":reads}

    def ident(self):
        return format(self.rng.getrandbits(96),"024x")

    def encode(self,grids,rev):
        sources = {k:{} for k in grids}
        if "xlsx" in self.formats:
            book = openpyxl.Workbook()
            book.active.title = "Ledger"
            book.create_sheet("History")
            for part,grid in grids.items():
                for row in grid:
                    book[part].append(row)
            data = io.BytesIO()
            book.save(data)
            for part in grids:
                sources[part]["xlsx"] = base64.b64encode(data.getvalue()).decode()
        for part,grid in grids.items():
            if "csv" in self.formats:
                stream = io.StringIO()
                csv.writer(stream).writerows(grid)
                sources[part]["csv"] = stream.getvalue()
            if "sql" in self.formats:
                self.sources[rev,part] = grid
                sources[part]["sql"] = digest(grid)
        return sources

    def store(self,doc,url=None):
        doc.update(url=url or ORIGIN+self.ident(),series=self.series,period="2025")
        self.docs[doc["url"]] = sign(self.keys["publisher"],doc)
        return {"url":doc["url"],"digest":digest(doc)}

    def issue(self,metadata):
        metadata["previous"] = self.feed[-1]["digest"] if self.feed else ""
        self.feed.append(self.store(metadata))
        self.index(metadata["rev"])

    def index(self,rev):
        nav = self.store({"kind":"bundle","history":list(self.feed)},
                         self.root if self.start=="supplied" else None)
        if self.start=="catalog":
            nav = self.store({"kind":"catalog","distribution":nav},self.root)
        self.snapshots[rev] = (self.docs,sign(self.keys["publisher"],nav))
        self.docs = {}

    def install(self,db):
        grant = {"kind":"offline-terms-v1","installation":db.info.dbname,"calendar":CALENDAR,
                 "period":"2025","root":self.root,"series":self.series,"formats":self.formats,
                 "start":self.start,"from":0,"until":105,"retain":150,"sla":8,
                 "family":"dated invoice adjustments with exemption","per_edition":1,"limit":3,
                 "rights":["activate","read","retain","calculate","lookup","publish","recover",
                           "withdraw","audit"],"glossary":{} if self.blind else self.glossary,
                 **{k:v for k,v in self.public.items() if k!="owner"}}
        db.execute("INSERT INTO authority VALUES(%s,%s)",
                   (self.public["owner"],Jsonb(sign(self.keys["owner"],grant))))
        db.execute("INSERT INTO clock VALUES(0,false,NULL)")
        self.publish(db,0)
        return grant

    def publish(self,db,rev):
        docs,head = self.snapshots[rev]
        for url,packet in docs.items():
            db.execute("INSERT INTO pages VALUES(%s,%s) ON CONFLICT(url) DO UPDATE SET "
                       "packet=excluded.packet",(url,Jsonb(packet)))
        for (r,part),grid in self.sources.items():
            if r==rev:
                for i,cells in enumerate(grid):
                    db.execute("INSERT INTO inputs VALUES(%s,%s,%s,%s)",(rev,part,i,Jsonb(cells)))
        for (r,key),answer in self.answers.items():
            if r==rev:
                db.execute("INSERT INTO vault VALUES(%s,%s,%s)",(r,key,answer))
        db.execute("UPDATE clock SET head=%s,t=%s",(Jsonb(head),CALENDAR[rev-1] if rev else 0))
