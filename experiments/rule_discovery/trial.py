"""Isolated supervisor. Only externally visible observations advance simulated time."""
import base64
import json
import os
import pwd
import secrets
import subprocess
import sys
import time
import zlib
from importlib.resources import files
from pathlib import Path

import psycopg
from judge import check, historical, reference, selftest
from publisher_rules import Publisher
from reporting_engine.ports import HOME, Installation, digest, read, sign, verify_stored, wire
from reporting_engine.services import inspect

ROLES = ["engine","incumbent","integrated"]


def admin(name="postgres"):
    return psycopg.connect(host=str(HOME/"socket"),dbname=name,autocommit=True)


def spawn(user,args,capture=False):
    ident = pwd.getpwnam(user)
    return subprocess.Popen(args,user=ident.pw_uid,group=ident.pw_gid,extra_groups=[],
                            cwd=HOME/user,stdout=subprocess.PIPE if capture else None,text=True,
                            env={"HOME":str(HOME/user),"GITHUB_ACTIONS":"true","LANG":"C.UTF-8",
                                 "PATH":"/usr/bin:/bin","PYTHONUNBUFFERED":"1",
                                 "PYTHONDONTWRITEBYTECODE":"1"})


def impact_expected(case,amounts):
    answers = {}
    for item in case["prior"]:
        answers[item["id"]] = "uncertain"
        labels = {(v>=item["threshold"])==item["outcome"] for v in amounts[item["key"]]}
        if len(labels)==1:
            answers[item["id"]] = "unchanged" if labels.pop() else "changed"
    return answers


class Arm:
    def __init__(self,role,pub):
        self.name = role
        dbname = "demo"+role
        self.workspace = str(HOME/dbname)
        self.pub = pub
        with admin() as db:
            db.execute(f"CREATE DATABASE {dbname}")
            db.execute(f"REVOKE CONNECT ON DATABASE {dbname} FROM public")
            db.execute(f"GRANT CONNECT ON DATABASE {dbname} TO {role},broker,observer,recipient")
        self.db = admin(dbname)
        self.db.execute(files("reporting_engine").joinpath("001.sql").read_text())
        self.grant = pub.install(self.db)
        self.children = []
        self.command("activate")
        for user in ("observer","recipient","broker"):
            self.children.append(spawn(user,[str(HOME/"base/bin/reporting-service"),user,self.workspace]))
        self.worker = self.command("follow")
        self.count = 0
        self.views = {}
        self.first_seen = {}

    def command(self,action,once=False):
        if self.name=="integrated":
            prefix = [str(HOME/"app/bin/dataforge"),"report","autonomous"]
        elif self.name=="engine":
            prefix = [str(HOME/"base/bin/reporting-engine")]
        else:
            prefix = [str(HOME/"sql/bin/python"),"maintained.py"]
        args = [*prefix,action,self.workspace]
        if once:
            args.append("--once")
        proc = spawn(self.name,args,action!="follow")
        if action=="follow":
            self.children.append(proc)
            return proc
        out,_ = proc.communicate(timeout=30)
        assert proc.returncode==0,(args,out)
        return json.loads(out) if out else {}

    def issue(self,rev):
        with self.db.transaction():
            self.db.execute("SELECT pg_advisory_xact_lock(5077)")
            self.pub.publish(self.db,rev)
            if rev==6:
                self.db.execute("INSERT INTO blocked VALUES(6,'independent edit')")
            if rev==4:
                self.db.execute("UPDATE clock SET t=31")

    def await_count(self,table,count):
        until = time.monotonic()+36
        while time.monotonic()<until:
            assert all(p.poll() is None for p in [*self.children[:3],self.worker]),self.name
            if self.db.execute(f"SELECT count(*) FROM {table}").fetchone()==(count,):
                return
            time.sleep(.06)
        raise RuntimeError((self.name,count,table,self.db.execute("TABLE gaps").fetchall(),
                            self.db.execute("SELECT rev FROM attempts").fetchall()))

    def sample(self,rev):
        if rev==5:
            assert not self.db.execute("SELECT 1 FROM attempts WHERE rev=5").fetchone()
            return
        if rev==3:
            return
        self.count += 5 if rev==4 else 3
        if rev==1:
            self.await_count("receipts",self.count)
            self.worker.kill()
            self.worker.wait(timeout=6)
            self.worker = self.command("follow")
            self.retry = self.command("follow",True)
        self.await_count("witnessed",self.count)
        # Record every exposure before allowing any later publication.
        snapshot = self.db.execute("SELECT rev,payload,files FROM editions ORDER BY rev").fetchall()
        for n,val,artifacts in snapshot:
            assert self.first_seen.setdefault(n,digest([val,artifacts]))==digest([val,artifacts])
            inspect(artifacts,val)
        board = self.db.execute("SELECT rev,payload FROM current_report").fetchone()
        assert board==(rev,dict((n,v) for n,v,_ in snapshot)[rev])
        self.views[rev] = digest(board)
        if rev==1:
            assert self.retry.wait(timeout=15)==0

    def finish(self):
        self.await_count("reconciled",23)
        self.worker.terminate()
        self.worker.wait(timeout=6)
        db = self.db
        assert db.execute("SELECT count(*) FROM activated").fetchone()==(1,)
        assert not db.execute("TABLE gaps").fetchall()
        assert not db.execute("TABLE blocked").fetchall()
        count = db.execute("SELECT count(*) FROM inquiries").fetchone()
        if self.name!="incumbent":
            for cmd in ("discover","status","coverage","verify","impact","explain"):
                view = self.command(cmd)
                assert view["coverage"]=="complete" and len(view["required"])==23,view
                assert sorted(view["late"])==[[3,"archive"],[3,"decision"]]
                assert view["spent"]==count[0]
        assert count==db.execute("SELECT count(*) FROM answers").fetchone()
        assert count==db.execute("SELECT count(*) FROM inquiries").fetchone()
        record = {"root":db.execute("TABLE authority").fetchone(),
                  "cases":[[n,sign(self.pub.keys["publisher"],c)] for n,c in self.pub.private.items()],
                  "attempts":db.execute("SELECT * FROM attempts ORDER BY rev").fetchall(),
                  "reads":db.execute("SELECT rev,id,query,packet FROM inquiries JOIN answers "
                                     "USING(rev,id) ORDER BY rev").fetchall(),
                  "impact":db.execute("SELECT * FROM assessments ORDER BY rev").fetchall(),
                  "receipts":db.execute("SELECT rev,reader,r.packet,w.packet FROM receipts r "
                                        "JOIN witnessed w USING(rev,reader) ORDER BY seq").fetchall()}
        data = base64.b64encode(zlib.compress(wire(record),9)).decode()
        for i in range(0,len(data),3000):
            print("PROOF",self.name,i//3000,data[i:i+3000])
        return record

    def grade(self,record):
        cases = self.pub.private
        attempts = dict(record["attempts"])
        assessments = dict(record["impact"])
        assert set(cases)==set(attempts)==set(assessments)==set(self.first_seen)
        exact = partial = 0
        for n,c in cases.items():
            p = attempts[n]
            d = p["decision"]
            reads = [k for rev,k,_,_ in record["reads"] if rev==n]
            print("CASE",self.name,n,self.pub.families[n-1],len(reads),d["missing"],
                  [r["basis"] for r in d["rules"]],flush=True)
            assert c["edition"]==p["edition"] and p["grant"]==digest(self.grant)
            check(c,d,reads)
            assert assessments[n]==impact_expected(c,reference(c))
            for a,b in d["values"].values():
                exact += int(a==b)
                partial += int(a!=b)
        before,after = (attempts[n]["decision"] for n in (8,9))
        assert before["rules"]==after["rules"]
        assert before["values"].keys()==after["values"].keys()
        assert sorted(new[0]-before["values"][k][0] for k,new in after["values"].items())==[0,0,0,1,11]
        required = {(n,name) for n in cases for name in ("archive","decision","dashboard")
                    if (n,name)!=(3,"dashboard")}
        last = ""
        for rev,name,ticket,obs in record["receipts"]:
            required.remove((rev,name))
            r = read(ticket,self.grant["receiver"])
            w = read(obs,self.grant["observer"])
            assert r["previous"]==last and r["proposal"]==digest(attempts[rev])
            last = digest(ticket)
            assert last==w["ticket"] and r["value"]==w["value"]==digest(reference(cases[rev]))
            assert cases[rev]["at"]<=r["at"]<=w["at"]
            if rev==3:
                assert 31<=r["at"]<=w["at"]<=40
            else:
                assert w["at"]<=cases[rev]["at"]+8
        assert not required
        print("RESULT",self.name,"observed 23 timely 21 late 2 exact",exact,"partial",partial,
              "reads",len(record["reads"]),flush=True)

    def close(self):
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)
        self.db.close()


def challenge_archive(workspace):
    # Only the supervisor may corrupt a copy of an observation. Every fault rolls back.
    lab = Installation(workspace)
    db = lab.db
    try:
        events = lab.events()
        proposal = dict(lab.proposals())[9]
        seen = {(9,"archive"),(9,"dashboard")}
        verify_stored(db,9,proposal,events[9],seen)
        tests = [
            ("UPDATE clock SET revoked=true","authority",lambda: lab.materials(9,audit=True)),
            ("UPDATE clock SET t=105","authority",lambda: lab.time("recover")),
            ("UPDATE clock SET t=75","calendar gap",lab.events),
            ("UPDATE activated SET digest=''","mandate",lab.active),
            ("UPDATE cells SET hi=hi+1 WHERE rev=9","SQL reader",
             lambda: verify_stored(db,9,proposal,events[9],seen)),
            ("UPDATE current_report SET rev=8","dashboard",
             lambda: verify_stored(db,9,proposal,events[9],seen)),
            ("UPDATE editions SET files='{}' WHERE rev=9","artifact",
             lambda: verify_stored(db,9,proposal,events[9],seen)),
        ]
        for sql,reason,probe in tests:
            with db.transaction(force_rollback=True):
                assert db.execute(sql).rowcount>0
                try:
                    probe()
                except ValueError as error:
                    assert reason in str(error),error
                else:
                    raise AssertionError(reason)
        assert lab.status("verify")["coverage"]=="complete"
        print("ROLLED BACK",len(tests),"authority, chronology and reader faults")
    finally:
        db.close()


def run(mode,group,start,condition):
    selftest()
    if mode=="practice":
        from practice import prose
        seed = "practice"
    elif mode=="repeat":
        from repeated import prose
        roster = json.loads(Path(__file__).with_name("regression.json").read_text())
        seed = roster[" ".join((group,start,condition))]
        print("REGRESSION",group,start,condition)
    else:
        assert mode=="scored"
        from unseen import prose
        seed = secrets.token_hex(32)
    print("COMMITMENT",digest(seed),flush=True)
    pub = Publisher(seed,group,start,condition,prose,mode=="practice")
    print("OWNER",pub.public["owner"],flush=True)
    for rev,case in pub.private.items():
        assert historical(dict(case,rows=pub.history[rev],basis=None))==[
            row["reported"] for row in pub.history[rev]]
    for role,key in [("observer","observer"),("recipient","receiver"),("broker","broker")]:
        path = HOME/role/"key"
        path.write_bytes(pub.keys[key].private_bytes_raw())
        os.chown(path,pwd.getpwnam(role).pw_uid,-1)
        path.chmod(0o400)
    arms = [Arm(role,pub) for role in ROLES]
    try:
        for rev in range(1,10):
            for arm in arms:
                if rev==3:
                    arm.worker.kill()
                    arm.worker.wait(timeout=5)
                arm.issue(rev)
            if rev==3:
                for arm in arms:
                    assert arm.db.execute("SELECT count(*) FROM attempts").fetchone()==(2,)
                assert [3,"archive"] in arms[0].command("coverage")["missing"]
                continue
            if rev==4:
                for arm in arms:
                    arm.worker = arm.command("follow")
            if rev==6:
                time.sleep(.6)
                for arm in arms:
                    assert not arm.db.execute("SELECT 1 FROM attempts WHERE rev=6").fetchone()
                    arm.db.execute("DELETE FROM blocked WHERE rev=6")
            for arm in arms:
                arm.sample(rev)
        records = [arm.finish() for arm in arms]
        assert arms[0].views==arms[2].views
        for arm,record in zip(arms,records,strict=True):
            arm.grade(record)
        challenge_archive(arms[0].workspace)
        print("REVEAL",seed,group,start,condition,flush=True)
    except Exception:
        for arm in arms:
            with arm.db.transaction():
                arm.db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                print("INTERRUPTED",arm.name,arm.db.execute("TABLE gaps").fetchall(),
                      arm.db.execute("SELECT rev,reader,packet FROM receipts ORDER BY seq").fetchall(),
                      arm.db.execute("TABLE witnessed").fetchall(),flush=True)
        print("FAILED_DRAW",seed,group,start,condition,flush=True)
        raise
    finally:
        for arm in arms:
            arm.close()


if __name__=="__main__":
    assert not sys.flags.optimize
    run(*sys.argv[1:])
