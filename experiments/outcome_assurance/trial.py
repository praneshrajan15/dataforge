"""Hosted supervisor. Publications and deadlines follow wall time, independent of sweeps."""

import json
import os
import pwd
import secrets
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from judge import grade
from publisher import TIMES, Issuer
from safety import admission

from dataforge.reports.assurance.protocol import authentic, sha, verify_history

HOME = Path("/tmp/assurance")
HERE = Path(__file__).parent


def admin(database="postgres"):
    return psycopg.connect(host=str(HOME/"socket"),dbname=database,autocommit=True)


def launch(user,argv,pipe=False):
    who = pwd.getpwnam(user)
    return subprocess.Popen(argv,cwd=HOME/user,user=who.pw_uid,group=who.pw_gid,
                            extra_groups=[],env={"PATH":os.environ["PATH"],"HOME":str(HOME/user),
                                                 "GITHUB_ACTIONS":"true","LANG":"C.UTF-8",
                                                 "PYTHONUNBUFFERED":"1"},
                            stdout=subprocess.PIPE if pipe else None,text=True)


class Installation:
    def __init__(self,role,issuer):
        self.role = role
        self.home = HOME/role
        with admin() as master:
            master.execute(f"CREATE DATABASE {role}")
            master.execute(f"REVOKE CONNECT ON DATABASE {role} FROM PUBLIC")
            master.execute(f"GRANT CONNECT ON DATABASE {role} TO {role},recipient,observer")
        self.db = admin(role)
        self.db.execute((HERE/"schema.sql").read_text())
        self.feed = issuer.install(self.db)
        self.grant = self.feed.grant
        self.processes = []
        self.worker = None
        self.retry = None
        self.case = (issuer.low,issuer.high,issuer.pool,issuer.names)
        print("ACTIVATE",role,self.grant["formats"],sha(self.grant),flush=True)
        self.command("activate")

    def command(self,action):
        args = (["dataforge","report","autonomous",action,str(self.home)]
                if self.role=="engine" else ["python","native.py",str(self.home),action])
        if action=="once" and self.role=="engine":
            args[3] = "follow"
            args.append("--once")
        proc = launch(self.role,args,action not in ("follow","once"))
        if action in ("follow","once"):
            self.processes.append(proc)
            return proc
        out,_ = proc.communicate(timeout=20)
        assert proc.returncode==0,(action,out)
        return json.loads(out) if out else {}

    def start(self):
        for user in ("recipient","observer"):
            self.processes.append(launch(user,["python",str(HOME/"services.py"),
                                               str(self.home),user]))
        self.worker = self.command("follow")

    def sample(self,count):
        receipts = self.db.execute(
            "SELECT r.packet,w.packet,r.payload FROM receipts r LEFT JOIN witnessed w "
            "USING(revision,reader) ORDER BY ordinal").fetchall()
        assert all(w is not None for _,w,_ in receipts), "missing reader"
        verify_history(self.grant,[(r,w) for r,w,_ in receipts])
        history = []
        for ticket,observation,payload in receipts:
            r = authentic(ticket,self.grant["receiver"])
            w = authentic(observation,self.grant["witness"])
            assert sha(payload)==r["value"]
            history.append({"revision":r["revision"],"reader":r["reader"],"received":r["at"],
                            "observed":w["at"],"payload":payload})
        if count==4:
            assert not any(r["revision"]==4 for r in history)
            count = 3
        late = grade(history,count,self.case)
        board = self.db.execute("SELECT revision,payload FROM dashboard").fetchone()
        assert board==(count,next(r["payload"] for r in history if r["revision"]==count))
        assert self.db.execute("SELECT count(*) FROM activated").fetchone()==(1,)
        print("SAMPLE",self.role,count,len(history),late,flush=True)

    def finish(self):
        self.worker.terminate()
        self.worker.wait(timeout=8)
        assert self.retry.wait(timeout=10)==0
        assert self.db.execute("SELECT count(*) FROM requests").fetchone()==(8,)
        assert self.db.execute("SELECT count(*) FROM reconciled").fetchone()==(23,)
        assert not self.db.execute("SELECT 1 FROM leases").fetchone()
        assert not self.db.execute("SELECT 1 FROM gaps").fetchone()
        leases = self.db.execute("SELECT operation,count(*) FROM lease_history GROUP BY 1").fetchall()
        assert dict(leases)==({} if self.grant["pinned"] else {"pause":8,"release":8})
        if self.role=="engine":
            for action in ("coverage","verify","status","explain","impact","discover"):
                view = self.command(action)
                assert (view["coverage"],view["required"],view["missing"])==("complete",23,[])
                assert len(view["late"])==2 and view["superseded_dashboard"]==[4]
                if action=="impact":
                    assert len(view["impact"])==8
                    print("IMPACT",json.dumps(view["impact"],separators=(",",":")))
                if action=="explain":
                    assert [i for i,_ in view["unresolved_at_publication"]]==[2,6]
                    print("EXPLAIN",json.dumps(view["details"],separators=(",",":")))
        print("ROOT",self.role,json.dumps(self.db.execute(
            "SELECT owner,mandate FROM authority").fetchone(),separators=(",",":")))
        for n,row in enumerate(self.db.execute(
            "SELECT r.packet,w.packet,r.payload FROM receipts r JOIN witnessed w "
            "USING(revision,reader) ORDER BY ordinal")):
            print("EVIDENCE",self.role,n,json.dumps(row,separators=(",",":")))
        print("RESULT",self.role,"8 publications 23 observed 2 late",leases,flush=True)

    def close(self):
        for p in self.processes:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=10)
        self.db.close()


def main():
    _,mode,group,start = sys.argv
    admission(admin)
    seed = "practice" if mode=="practice" else secrets.token_hex(24)
    print("COMMITMENT",sha(seed),flush=True)
    formats = ["sql","csv","xlsx"] if group=="linked" else [group]
    issuer = Issuer(seed,formats,start=="supplied",mode=="practice")
    for role,key in [("observer",issuer.witness),("recipient",issuer.receiver)]:
        path = HOME/role/"key"
        path.write_bytes(key.private_bytes_raw())
        os.chown(path,pwd.getpwnam(role).pw_uid,-1)
        path.chmod(0o400)
    arms = [Installation(name,issuer) for name in ("engine","incumbent")]
    try:
        for arm in arms:
            arm.start()
        time.sleep(3)
        for arm in arms:
            arm.db.execute("UPDATE control SET started=clock_timestamp()")
        for tick in range(81):
            while arms[-1].db.execute("SELECT tick()").fetchone()[0] < tick:
                time.sleep(.03)
            for arm in arms:
                assert all(p.poll() is None for p in arm.processes[:2]),"reader stopped"
                if tick in TIMES:
                    rev = TIMES.index(tick)+1
                    with arm.db.transaction():
                        arm.db.execute("SELECT pg_advisory_xact_lock(3501)")
                        if rev==6:
                            arm.db.execute("INSERT INTO holds VALUES(6,'operator maintenance')")
                        arm.feed.issue(rev)
                if tick==53:
                    assert arm.db.execute("SELECT count(*) FROM holds").fetchone()==(1,)
                    assert not arm.db.execute("SELECT 1 FROM requests WHERE revision=6").fetchone()
                    arm.db.execute("DELETE FROM holds WHERE revision=6")
                if tick==28:
                    assert arm.worker.poll() is None
                    arm.worker.kill()
                    arm.worker.wait(timeout=5)
                if tick==42:
                    arm.worker = arm.command("follow")
                    arm.retry = arm.command("once")
                if tick in [at+8 for at in TIMES]:
                    arm.sample((tick+1)//10)
            if tick==34:
                view = arms[0].command("coverage")
                assert [4,"archive"] in view["missing"] and [3,"archive"] in view["missing"],view
                assert [3,"dashboard"] in view["missing"] and len(view["missing"])==6,view
                print("OUTAGE",view,flush=True)
        for arm in arms:
            arm.finish()
        print("REVEAL",seed,group,start,flush=True)
    finally:
        for arm in arms:
            arm.close()


if __name__=="__main__":
    main()
