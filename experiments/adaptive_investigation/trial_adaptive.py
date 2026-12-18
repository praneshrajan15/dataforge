"""Hosted services and simulated clock. Each paid observation advances time."""
import json
import os
import pwd
import secrets
import sys
import time
from collections import Counter
from pathlib import Path

from psycopg.types.json import Jsonb

BASE = Path(__file__).resolve().parent
OLD = BASE.parent/"outcome_assurance"
sys.path.insert(0,str(OLD))
from admission import controls
from referee import attack, evaluate, grade
from safety import admission
from scenarios import TIMES, History
from trial import HOME, admin, launch

from dataforge.reports.assurance.protocol import authentic, sha, sign
from dataforge.reports.investigation.audit import certify


class Arm:
    def __init__(self,history,role):
        name = "inquiry"+role
        self.name,self.role,self.history = name,role,history
        self.root = HOME/name
        self.processes = []
        with admin() as db:
            db.execute(f"CREATE DATABASE {name}")
            db.execute(f"REVOKE CONNECT ON DATABASE {name} FROM PUBLIC")
            db.execute(f"GRANT CONNECT ON DATABASE {name} TO {role},observer,recipient")
        self.db = admin(name)
        self.db.execute((OLD/"schema.sql").read_text())
        self.db.execute((BASE/"schema.sql").read_text())
        self.feed = history.install(self.db)
        self.grant = self.feed.grant
        self.docs = {}
        self.expected = {}
        self.usage = Counter()
        self.keys = set()
        self.ask("activate")
        for user in ("observer","recipient"):
            self.processes.append(launch(user,["python",str(HOME/"services.py"),str(self.root),user]))
        self.worker = self.ask("follow")

    def ask(self,action,once=False):
        if self.role=="engine":
            argv = ["dataforge","report","autonomous",action,str(self.root)]
            if once:
                argv.append("--once")
        else:
            argv = ["python","maintained.py",str(self.root),action]
            if once:
                argv.append("--once")
        process = launch(self.role,argv,action!="follow")
        if action=="follow":
            self.processes.append(process)
            return process
        output,_ = process.communicate(timeout=45)
        assert process.returncode==0,(action,output)
        return json.loads(output) if output else {}

    def publish(self,rev):
        with self.db.transaction():
            self.db.execute("SELECT pg_advisory_xact_lock(3501)")
            self.db.execute("UPDATE control SET moment=%s",(TIMES[rev-1],))
            if rev==6:
                self.db.execute("INSERT INTO holds VALUES(6,'operator')")
            self.docs[rev] = self.history.publish(self.feed,rev)

    def answer(self):
        db = self.db
        with db.transaction():
            db.execute("SELECT pg_advisory_xact_lock(3501)")
            pending = db.execute("SELECT revision,step,question,proof FROM inquiries JOIN strategies "
                                 "USING(revision) LEFT JOIN replies USING(revision,step) "
                                 "WHERE answer IS NULL").fetchall()
            if not pending:
                return False
            assert len(pending)==1
            rev,step,q,proof = pending[0]
            t,revoked = db.execute("SELECT tick(),revoked FROM control").fetchone()
            assert not revoked and t==q["at"] and t<self.grant["expires"]
            assert not db.execute("SELECT 1 FROM holds WHERE revision=%s",(rev,)).fetchone()
            assert {"lookup","retain"}<=set(self.grant["rights"])
            assert q["event"]==sha(self.docs[rev]) and q["plan"]==sha(proof)
            assert q["grant"]==sha(self.grant)
            old = db.execute("SELECT answer FROM replies WHERE revision=%s ORDER BY step",(rev,))
            previous = [r[0] for r in old]
            assert len(previous)==step-1 and q["previous"]==(sha(previous[-1]) if previous else "")
            k = q["key"]
            _,_,_,_,sources,hidden,_,_,_ = self.history.events[rev-1]
            f = sources[k]
            packets = db.execute("SELECT packet FROM pages WHERE packet->'body'->>'id'=%s",(k,))
            public, = [authentic(p,self.grant["publisher"]) for p, in packets]
            assert q["source"]==sha(public) and f.items()<=public.items()
            end = max(t,f["opens"])+f["delay"]
            policy = self.grant["investigation"]
            assert f["purpose"]==policy["purpose"] and f["state"]=="active"
            assert f["retain"]>=self.grant["audit_until"] and end<min(f["until"],self.grant["expires"])
            assert (rev,k) not in self.keys
            self.keys.add((rev,k))
            self.usage[rev] += f["cost"]
            assert self.usage[rev]<=policy["caps"][rev-1] and sum(self.usage.values())<=policy["budget"]
            body = {"step":step,"grant":sha(self.grant),"request":sha(q),"key":k,
                    "bit":hidden[k],"at":end,"cost":f["cost"]}
            db.execute("UPDATE control SET moment=%s",(end,))
            db.execute("INSERT INTO replies VALUES(%s,%s,%s)",
                       (rev,step,Jsonb(sign(self.history.broker,body))))
            return True

    def wait(self,upto):
        db = self.db
        stop = time.monotonic()+50
        count = upto*3-int(upto>=5)
        while time.monotonic()<stop:
            assert all(p.poll() is None for p in self.processes[:2]+[self.worker])
            if self.answer() and len(self.keys)==1:
                self.worker.kill()
                self.worker.wait(timeout=5)
                self.worker = self.ask("follow")
                self.retry = self.ask("follow",True)
            if db.execute("SELECT count(*) FROM witnessed").fetchone()==(count,):
                return
            time.sleep(.035)
        raise RuntimeError((self.role,upto,db.execute("TABLE gaps").fetchall(),
                            db.execute("SELECT revision FROM requests").fetchall()))

    def check(self,rev):
        db = self.db
        doc = self.docs[rev]
        policy = self.grant["investigation"]
        answers = [authentic(r[0],policy["key"]) for r in db.execute(
            "SELECT answer FROM replies WHERE revision=%s ORDER BY step",(rev,))]
        known = {o["key"]:o["bit"] for o in answers}
        expected = evaluate(self.history,rev,known)
        family,raw,_,_,facts,_,_,_,_ = self.history.events[rev-1]
        start,cap,proof,result,basis = db.execute(
            "SELECT opened,cap,proof,result,basis FROM strategies JOIN requests USING(revision) "
            "WHERE revision=%s",(rev,)).fetchone()
        assert start>=TIMES[rev-1] and cap==policy["caps"][rev-1]
        if rev in (4,5):
            assert start>=42
        certify(self.grant,doc,facts,[[k,x,0,0,0] for k,x in raw.items()],start,cap,proof,
                answers,(result,basis))
        assert expected==result
        for name in ("archive","decision","dashboard"):
            if name!="dashboard" or rev!=4:
                self.expected[rev,name] = sha(doc),expected,doc["at"],doc["due"]
        print("CASE",self.role,rev,family,json.dumps([proof,basis,result],separators=(",",":")))
        # Detached review has the public policy and business inputs, never a private key.
        evidence = {k:doc[k] for k in ("rev","at","as_of","rules","due","prior","withdraws",
                                       "previous","together","bounds")}
        evidence.update(source=sha(doc),components=raw,registers=facts,opened=start,cap=cap,
                        grant=sha(self.grant),strategy=proof,basis=basis)
        packet = sign(self.history.issuer.publisher,evidence)
        print("RECORD",self.role,rev,json.dumps(packet,separators=(",",":")))

    def snapshot(self):
        rows = self.db.execute("SELECT r.packet,w.packet,r.payload FROM receipts r JOIN witnessed w "
                               "USING(revision,reader) ORDER BY ordinal").fetchall()
        score = grade(self.grant,rows,self.expected)
        current = max(k for k,_ in self.expected)
        assert self.db.execute("TABLE dashboard").fetchone()==(
            current,self.expected[current,"dashboard"][1])
        return score,rows

    def finish(self):
        self.worker.terminate()
        self.worker.wait(timeout=8)
        db = self.db
        score,rows = self.snapshot()
        attack(self.grant,rows,self.expected)
        assert score["observed"]==23 and score["late"]==2
        assert db.execute("SELECT count(*) FROM requests").fetchone()==(8,)
        assert db.execute("SELECT count(*) FROM activated").fetchone()==(1,)
        assert not db.execute("TABLE gaps").fetchone()
        assert not db.execute("TABLE leases").fetchone()
        leases = dict(db.execute("SELECT operation,count(*) FROM lease_history GROUP BY 1").fetchall())
        assert leases==({} if self.grant["pinned"] else {"pause":8,"release":8})
        assert self.retry.wait(timeout=10)==0
        if self.role=="engine":
            for action in ("verify","explain","coverage","status","impact","discover"):
                info = self.ask(action)
                assert info["coverage"]=="complete" and len(info["late"])==2,info
                assert info["spent"]==sum(self.usage.values())
                if action=="explain":
                    print("VIEW",json.dumps(info,separators=(",",":")))
        assert db.execute("SELECT count(*) FROM inquiries").fetchone()==(len(self.keys),)
        score.update(reads=len(self.keys),cost=sum(self.usage.values()))
        print("SUMMARY",self.role,json.dumps(score,sort_keys=True),flush=True)
        print("ROOT",self.role,json.dumps(db.execute("TABLE authority").fetchone(),separators=(",",":")))
        for label,sql in [("READ",("SELECT * FROM inquiries JOIN replies USING(revision,step) "
                                 "ORDER BY revision,step")),
                          ("RECEIPT",("SELECT r.packet,w.packet,r.payload FROM receipts r "
                                     "JOIN witnessed w USING(revision,reader) ORDER BY ordinal"))]:
            for n,row in enumerate(db.execute(sql)):
                print(label,self.role,n,json.dumps(row,separators=(",",":")))
        return score

    def close(self):
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        self.db.close()


def main(mode,group,start):
    assert not sys.flags.optimize
    admission(admin)
    controls(admin)
    seed = "practice" if mode=="practice" else secrets.token_hex(32)
    print("COMMITMENT",sha(seed),flush=True)
    formats = ["sql","csv","xlsx"] if group=="linked" else [group]
    history = History(seed,formats,start=="supplied",mode=="practice")
    for role,key in [("observer",history.issuer.witness),("recipient",history.issuer.receiver)]:
        path = HOME/role/"key"
        path.write_bytes(key.private_bytes_raw())
        os.chown(path,pwd.getpwnam(role).pw_uid,-1)
        path.chmod(0o400)
    arms = [Arm(history,role) for role in ("engine","incumbent")]
    try:
        for rev in range(1,9):
            for arm in arms:
                if rev==4:
                    if hasattr(arm,"retry"):
                        assert arm.retry.wait(timeout=10)==0
                    arm.worker.kill()
                    arm.worker.wait(timeout=6)
                arm.publish(rev)
                if rev==5:
                    arm.db.execute("UPDATE control SET moment=42")
                    arm.worker = arm.ask("follow")
            if rev==4:
                for arm in arms:
                    assert not arm.db.execute("SELECT 1 FROM strategies WHERE revision=4").fetchone()
                view = arms[0].ask("coverage")
                assert [4,"decision"] in view["missing"] and [4,"archive"] in view["missing"]
                continue
            if rev==6:
                time.sleep(.4)
                for arm in arms:
                    assert not arm.db.execute("SELECT 1 FROM strategies WHERE revision=6").fetchone()
                    arm.db.execute("DELETE FROM holds WHERE revision=6")
            for arm in arms:
                arm.wait(rev)
                if rev==5:
                    arm.check(4)
                arm.check(rev)
                arm.snapshot()
        scores = [arm.finish() for arm in arms]
        print("PAIR",scores,flush=True)
        print("REVEAL",seed,group,start,flush=True)
    finally:
        for arm in arms:
            arm.close()


if __name__=="__main__":
    main(*sys.argv[1:])
