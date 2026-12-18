"""Trusted event driver. Children see only issued material, a clock and their own receiver."""

import hashlib
import json
import os
import pwd
import secrets
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from boundaries import boundaries
from judge import challenge, demand, grade, oracle
from publisher import Publisher, history, sha

BASE = Path("/tmp/standing")
HERE = Path(__file__).resolve().parent
TICKS = (1,6,11,16,21,26,41,51,54,61,71,74,81,91,96)


def child(role, args, home, **options):
    account = pwd.getpwnam(role)
    return subprocess.Popen(args, user=account.pw_uid, group=account.pw_gid, extra_groups=[],
                            cwd=home, env={"HOME": str(home), "PATH": os.environ["PATH"],
                                               "LANG": "C.UTF-8", "GITHUB_ACTIONS": "true",
                                               "PYTHONUNBUFFERED": "1"},
                            text=True, **options)


def wait_for(process, test):
    start = time.monotonic()
    while not test():
        if process.poll() is not None or time.monotonic()-start > 75:
            raise RuntimeError(("worker stopped or stalled",process.poll()))
        time.sleep(.05)


def admin(name="postgres"):
    return psycopg.connect(host=str(BASE/"socket"),dbname=name,autocommit=True)


def run(name, readers, supplied, series, role):
    root = BASE/name
    root.mkdir(mode=0o750)
    account = pwd.getpwnam(role)
    os.chown(root,0,account.pw_gid)
    (root/"web").mkdir()
    publisher = Publisher(root,readers,supplied,series)
    publisher.advance(1,1)
    with admin() as master:
        master.execute(f"CREATE DATABASE {name}")
        master.execute(f"REVOKE CONNECT ON DATABASE {name} FROM PUBLIC")
        master.execute(f"GRANT CONNECT ON DATABASE {name} TO {role},observer")
    db = admin(name)
    db.execute((HERE/"schema.sql").read_text())
    pub = publisher.owner.public_key().public_bytes_raw().hex()
    db.execute("INSERT INTO environment VALUES(%s,1,1,false)",(pub,))
    observer = child("observer",["python",str(BASE/"observer.py"),name], BASE/"observer",
                     stdout=subprocess.PIPE,stdin=subprocess.PIPE)
    worker = None
    rival = None
    home = BASE/role

    def call(action,*options,capture=False):
        args = (["dataforge","report","autonomous"] if role=="dfsearch" else
                ["python",str(home/"native.py")])
        return child(role,[*args,action,str(root),*options],home,
                     stdout=subprocess.PIPE if capture else subprocess.DEVNULL)

    def once(action):
        proc = call(action,capture=True)
        output,_ = proc.communicate(timeout=60)
        if proc.returncode:
            raise RuntimeError((action,output))
        return json.loads(output)

    def check():
        observer.stdin.write("read\n")
        observer.stdin.flush()
        return json.loads(observer.stdout.readline())

    try:
        print("BEGIN",name,role,supplied,readers,flush=True)
        assessment = once("discover")
        print("DISCOVER",json.dumps(assessment)[:1800],flush=True)
        demand(len(assessment["excluded"]) == 3 and
               isinstance(next(iter(assessment["assessment"].values())),dict),"initial discovery")
        demand(once("activate")["active"], "activation")
        # Block only the post-commit observation. Kill the client after acceptance.
        with db.transaction():
            db.execute("LOCK TABLE observations IN ACCESS EXCLUSIVE MODE")
            worker = call("follow")
            wait_for(worker,lambda: db.execute("SELECT count(*) FROM history").fetchone()[0]
                     == len(readers))
            worker.kill()
            worker.wait(timeout=10)
        worker = call("follow")
        for epoch,minute in enumerate(TICKS,1):
            if epoch > 1:
                with db.transaction():
                    db.execute("SELECT pg_advisory_xact_lock(98341)")
                    publisher.advance(minute,epoch)
                    db.execute("UPDATE environment SET minute=%s,epoch=%s",(minute,epoch))
            if minute == 41:
                rival = call("follow","--once")
            wait_for(worker,lambda epoch=epoch:db.execute("SELECT 1 FROM sweeps WHERE epoch=%s",
                                              (epoch,)).fetchone())
            if rival is not None:
                demand(rival.wait(timeout=60) == 0,"ordinary retry")
                rival = None
            sample = check()
            total = grade(sample,oracle(series,readers,minute),readers)
            print("CLOCK", name, minute, total, flush=True)
        worker.terminate()
        worker.wait(timeout=10)
        status,verified = once("status"),once("verify")
        demand(not verified["gaps"] and verified["rechecked"] == 11
               and verified["outcomes"] == status["outcomes"],"operator receipts")
        events = [r[-1] for r in sample["attempts"]]
        demand(events.count("reconciled")==1 and events.count("recover")==1
               and not sample["pauses"],"reconciliation and pause ownership")
        observer.stdin.write("perturb\n")
        observer.stdin.flush()
        changed = json.loads(observer.stdout.readline())
        demand(changed == (11 if "xlsx" in readers else 0),"perturbation roster")
        print("PERTURBED",name,changed,flush=True)
        print("OUTCOME",name,json.dumps(verified,separators=(",",":")),flush=True)
        print("RESULT",name,role,"corrections=3", "receipts",total,"lifetime",sample["spent"],
              "held",2*len(readers),"late",len(readers),events,flush=True)
        return total
    finally:
        for process in [worker,rival,observer]:
            if process and process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        db.close()


def main():
    challenge()
    boundaries(admin)
    practice = sys.argv[1] == "practice"
    group = sys.argv[2]
    readers = ["sql","xlsx","csv"] if group=="linked" else [group]
    seed = "disclosed" if practice else secrets.token_hex(24)
    print("COMMITMENT",sha(seed.encode()),flush=True)
    scores = {}
    for supplied in ([False] if practice else [True,False]):
        unique = hashlib.sha256((seed+group+str(supplied)).encode()).hexdigest()
        series = history(unique,readers,practice)
        for role in ("dfsearch","dfnative"):
            name = "trial"+str(len(scores))
            scores[role,supplied] = run(name,readers,supplied,series,role)
    demand(len(scores) == (2 if practice else 4),"complete installations")
    print("REVEAL",seed,group,scores,flush=True)


if __name__ == "__main__":
    main()
