"""Admission controls run only inside the isolated job, before drawing new histories."""

from copy import deepcopy
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from judge import mutations
from psycopg.types.json import Jsonb
from publisher import Issuer, Publication
from services import release, reserve

from dataforge.reports.assurance.analysis import assess
from dataforge.reports.assurance.protocol import (
    decode_grid,
    fence,
    sha,
    sign,
    verify_history,
)
from dataforge.reports.assurance.worker import (
    coverage,
    discover,
    resolve,
    restricted_status,
    submit,
)
from dataforge.reports.autonomous.catalog import roles


def reject(label,fn):
    try:
        fn()
    except (InvalidSignature,ValueError) as error:
        assert label in str(error), (label,str(error))
    else:
        raise AssertionError("escaped "+label)


def admission(admin):
    mutations()
    with admin() as control:
        control.execute("CREATE DATABASE controls")
    issuer = Issuer("public controls",["csv"],False,True)
    with admin("controls") as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())
        publication = issuer.install(db)
        assert isinstance(publication,Publication)
        grant = publication.grant
        assert not discover(db,grant)
        db.execute("UPDATE control SET started=clock_timestamp()-interval '2 seconds'")
        reject("meaning",lambda:roles(["not_settled"]))
        reject("meaning",lambda:roles(["allowance_cents"]))
        schema = grant["dictionaries"][1]
        raw = [["entry",10000,500,1,0]]
        assert decode_grid(list(schema),raw,schema,grant)==[["entry",100,5,0,0]]
        reject("component",lambda:decode_grid(list(schema),raw*2,schema,grant))
        altered = dict(schema,not_settled=["flag","settled"])
        reject("meaning",lambda:decode_grid(list(altered),raw,altered,grant))
        reject("incomplete",lambda:discover(db,grant))
        publication.issue(1)
        first = discover(db,grant)
        assert len(coverage(db,grant,first,"coverage")["missing"])==3
        db.execute("UPDATE control SET started=clock_timestamp()-interval '12 seconds'")
        reject("incomplete",lambda:discover(db,grant))
        publication.issue(2)
        history = discover(db,grant)
        assert [2,"archive"] in [list(k) for k in coverage(db,grant,history,"verify")["missing"]]
        result = resolve(db,grant,history[1])
        # Preload a genuine receipt for a dashboard whose cache still contains old data.
        signed = sign(issuer.receiver,{"reader":"dashboard","revision":2,"at":12,
                      "value":sha(result["result"]),"previous":"","mandate":sha(grant),
                      "source":sha(history[1])})
        seen = sign(issuer.witness,{"ticket":sha(signed),"value":sha(result["result"]),"at":12})

        with db.transaction(force_rollback=True):
            db.execute("INSERT INTO receipts(revision,reader,packet,payload) "
                       "VALUES(2,'dashboard',%s,%s)",(Jsonb(signed),Jsonb(result["result"])))
            db.execute("INSERT INTO witnessed VALUES(2,'dashboard',%s)",(Jsonb(seen),))
            db.execute("INSERT INTO board VALUES(true,1,'{}')")
            reject("stale dashboard",lambda:coverage(db,grant,history,"verify"))
        a,b = issuer.names
        assert result["result"]["bounds"]=={a:[54,64],b:[36,46]}
        assert len(result["basis"]["need"])==1 and len(result["basis"]["alternatives"])==2
        bad = dict(history[1],bounds={a:[1,2]})
        reject("contradictory",lambda:resolve(db,grant,bad))
        reject("consistent",lambda:assess(grant,history[1],[["x",1,0,0,0]],{"x":[]}))
        with db.transaction(force_rollback=True):
            db.execute("DELETE FROM pages WHERE url=%s",(history[1]["url"],))
            reject("missing",lambda:submit(db,grant,history[1],result,2))
        db.execute("INSERT INTO holds VALUES(2,'uncertain acceptance')")
        reject("hold",lambda:submit(db,grant,history[1],result,2))
        db.execute("DELETE FROM holds")
        reject("authorization",lambda:fence(db,dict(grant,rights=[]),1,"recover"))
        token = reserve(db,grant,2)
        assert token and reserve(db,grant,2) is None
        db.execute("INSERT INTO holds VALUES(2,'independent maintenance')")
        reject("ownership",lambda:release(db,2,"somebody else"))
        release(db,2,token)
        assert db.execute("SELECT count(*) FROM holds").fetchone()[0]==1
        db.execute("DELETE FROM holds")
        old = reserve(db,grant,2)
        db.execute("UPDATE leases SET until_tick=tick()-1")
        new = reserve(db,grant,2)
        assert old!=new
        reject("ownership",lambda:release(db,2,old))
        db.execute("UPDATE control SET revoked=true")
        reject("authorization",lambda:fence(db,grant,2,"publish"))
        status = restricted_status(db,grant)
        assert status["leases"]==1 and status["state"]=="revoked" and "result" not in status
        db.execute("UPDATE control SET started=clock_timestamp()-interval '110 seconds',revoked=false")
        assert restricted_status(db,grant)["state"]=="expired"
        reject("authorization",lambda:fence(db,grant,2,"resume"))
        assert not db.execute("SELECT 1 FROM requests").fetchone()
        ticket = sign(issuer.receiver,{"revision":1,"reader":"archive","value":"v",
                                      "at":1,"previous":"","mandate":sha(grant)})
        proof = sign(issuer.witness,{"ticket":sha(ticket),"value":"v","at":2})
        assert verify_history(grant,[(ticket,proof)])=={(1,"archive")}
        fake = deepcopy(ticket)
        fake["body"]["value"]="f"*64
        reject("",lambda:verify_history(grant,[(fake,proof)]))
        wrong = sign(issuer.witness,{"ticket":sha(ticket),"value":"old","at":2})
        reject("continuity",lambda:verify_history(grant,[(ticket,wrong)]))
        reject("continuity",lambda:verify_history(grant,[(ticket,proof),(ticket,proof)]))
        print("SAFETY missed-revision incomplete-history signed-fields units duplicate-component "
              "contradiction stale-source unknown-acceptance expired-lease operator-hold "
              "lost-owner revocation forged-receipt stale-reader repeated-effect redaction stale-cache")
