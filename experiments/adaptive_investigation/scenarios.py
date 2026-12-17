"""The synthetic publisher has no access to either investigator or their scores."""
import base64
import csv
import io
import random

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from openpyxl import Workbook
from psycopg.types.json import Jsonb
from publisher import DICTIONARIES, Issuer

from dataforge.reports.assurance.protocol import sha, sign

TIMES = [1,11,21,31,36,51,61,71]


class History:
    def __init__(self,seed,formats,supplied,practice):
        rng = random.Random(seed+"history")
        owner = self.issuer = Issuer(seed,formats,supplied,practice)
        self.broker = Ed25519PrivateKey.generate()
        self.events = []
        self.prior = []
        a,b = owner.names
        x,y,p,q = owner.keys
        for who,threshold,deadline in [(a,owner.low+rng.randint(2,6),3),
                                        (b,owner.high+rng.randint(1,4),5),
                                        (a,owner.low-rng.randint(1,8),8)]:
            self.prior.append({"id":f"d{rng.getrandbits(48):012x}","entity":who,
                               "threshold":threshold,"outcome":bool(rng.randrange(2)),
                               "edition":"issued","within":deadline})
        families = ["fork","shared","priority","hidden","authority","conditional"]
        if practice:
            families = ["fork"]*6
        rng.shuffle(families)
        families[3:3] = ["snapshot","consolidated"]
        for rev,(at,kind) in enumerate(zip(TIMES,families,strict=True),1):
            labels = rng.sample([f"r{rng.getrandbits(48):012x}" for _ in range(8)],8)
            secret = {k:rng.randrange(2) for k in labels}
            sources = {k:{"id":k,"kind":rng.choice(["register","deed","ledger"]),
                          "edition":rev,"published":at,"period":owner.business,
                          "origin":owner.publisher.public_key().public_bytes_raw().hex(),
                          "opens":at,"until":at+9,"delay":1,"cost":1,"retain":150,
                          "purpose":"allocation","state":"active"} for k in labels}
            rng.shuffle(labels)
            root,u,v,l,m,n,o,decoy = labels
            price = owner.pool
            adjust = rng.randint(0,1)
            raw = {x:owner.low+adjust,y:owner.high,p:price-2,q:2}
            inverted = rng.randrange(2)
            def flag(k,zero=a,one=b,inverted=inverted):
                return [k,one,zero] if inverted else [k,zero,one]

            rule = flag(root,[u,flag(l),flag(m)],[v,flag(n),flag(o)])
            routes = {x:a,y:b,p:rule,q:rule}
            budget = 3
            grouped = [p,q]
            if kind=="shared":
                routes[q] = flag(root,flag(m),flag(l))
                routes[p] = flag(root,flag(l),flag(m))
                grouped = []
                sources[root]["until"] = at+2
            if kind=="priority":
                routes[p],routes[q] = flag(u),flag(v)
                grouped = []
                sources[u]["cost"] = sources[v]["cost"] = 2
            if kind=="conditional":
                routes[p] = routes[q] = [v,flag(n),flag(l)]
                sources[v]["cost"] = 2
                sources[l]["opens"] = at+2
                sources[n]["delay"] = 2
            if kind=="hidden":
                routes[p] = routes[q] = flag(u)
                sources[u]["state"] = "withdrawn"
            if kind=="authority":
                routes[p] = flag(v)
                routes[q] = flag(n)
                grouped = []
                sources[n]["purpose"] = "marketing"
                sources[l]["retain"] = at+3
            if kind=="snapshot":
                routes[p] = routes[q] = rng.choice([a,b])
            if kind=="consolidated":
                routes[p] = routes[q] = flag(root)
                sources[root]["until"] = at+9
            sources[decoy]["until"] = at+1
            sources[decoy]["cost"] = 2
            # Hidden truth comes from the administrative transfers, before public encoding.
            def assignment(term,secret=secret):
                if isinstance(term,str):
                    return term
                return assignment(term[1+secret[term[0]]])
            trace = {k:assignment(term) for k,term in routes.items()}
            self.events.append((kind,raw,routes,grouped,sources,secret,trace,budget,adjust))

    def install(self,db):
        feed = self.issuer.install(db)
        grant = feed.grant
        caps = [3]*8
        policy = {"key":self.broker.public_key().public_bytes_raw().hex(),"caps":caps,
                  "budget":24,"sources":["register","deed","ledger"],"purpose":"allocation"}
        grant.update(schedule=TIMES,prior_hash=sha(self.prior),investigation=policy)
        db.execute("UPDATE authority SET mandate=%s",(Jsonb(sign(self.issuer.owner,grant)),))
        return feed

    def publish(self,feed,rev):
        db = feed.db
        owner = self.issuer
        _,raw,rules,together,facts,_,_,_,adjust = self.events[rev-1]
        at = TIMES[rev-1]
        # One unit of protected work changes across editions.
        manual = 1+adjust
        cols = DICTIONARIES[rev%2]
        scale = 100 if rev%2 else 1
        physical = []
        for i in owner.order:
            key = owner.keys[i]
            fixed = manual if i==0 else 0
            credit = 1 if i<2 else 0
            settled = i%2
            gross = raw[key]-fixed-credit*(1-settled)
            physical.append([key,gross*scale,credit*scale,settled^(rev%2),fixed])
        sources = {}
        for fmt in owner.formats:
            if fmt=="sql":
                for n,row in enumerate(physical):
                    db.execute("INSERT INTO source_rows VALUES(%s,%s,%s)",(rev,n,Jsonb(row)))
                sources[fmt] = {"fields":list(cols),"data":sha(physical)}
            elif fmt=="csv":
                buf = io.StringIO()
                csv.writer(buf).writerows([list(cols),*physical])
                sources[fmt] = buf.getvalue()
            else:
                file = io.BytesIO()
                wb = Workbook()
                wb.active.title = "Components"
                wb.active.append(list(cols))
                for row in physical:
                    wb.active.append(row)
                wb.save(file)
                sources[fmt] = base64.b64encode(file.getvalue()).decode()
        links = [feed.put(dict(f)) for f in facts.values()]
        catalog = feed.put({"kind":"registers","rev":rev,"links":links})
        doc = {"rev":rev,"at":at,"from":"parent","as_of":owner.business,
               "definition":"allocate","dictionary":cols,"sources":sources,"rules":rules,
               "options":dict.fromkeys(raw,owner.names),"together":together,"bounds":{},
               "prior":self.prior,"due":{d["id"]:at+d["within"] for d in self.prior},
               "directory":catalog,"previous":feed.history[-1]["digest"] if rev>1 else "",
               "withdraws":3 if rev==6 else None}
        if rev==6:
            doc["withdrawn_digest"] = feed.history[2]["digest"]
        feed.history.append(feed.put(doc))
        feed.index()
        return doc
