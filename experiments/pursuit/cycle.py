"""Drive successive enrolled editions through isolated installed workers and an independent reader."""

import csv
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dataforge.evidence import forks, routes as policy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import account
import contrast
import judge
import longitudinal
import review_answers
import routes
import series

from judge import dump, sha


def chain(cases):
    """Combine due fields, with a single immutable table of keys and protected values."""
    columns = [f"Due{i+1}" for i in range(len(cases))]
    header, *rows = account.read(cases[0]["csv"].encode())
    column = cases[0]["column"]
    pos = header.index(column)
    omit = lambda row: row[:pos] + row[pos+1:]
    assert not set(header) & set(columns)
    protected = list(map(omit, [header, *rows]))
    table = [row[:] for row in protected]
    output = []
    for idx, case in enumerate(cases):
        assert case["column"] == column
        current = account.read(case["csv"].encode())
        assert list(map(omit, current)) == protected
        for n, row in enumerate(current):
            table[n].append(row[pos] if n else columns[idx])
        def rename(text):
            return re.sub(rf"\b{re.escape(column)}\b", columns[idx], text)
        output.append(dict(case, column=columns[idx],
                           visible={k:rename(v) for k,v in case["visible"].items()},
                           pages=[dict(p, text=rename(p["text"])) for p in case["pages"]]))
    stream = io.StringIO(newline="")
    csv.writer(stream, lineterminator="\n").writerows(table)
    return [dict(c, csv=stream.getvalue()) for c in output]


def curriculum():
    first, second, third = series.practice(), contrast.practice(), routes.practice(follow=True)
    rules = policy.fit(third["outcomes"])
    cfg = dict(history=first["traces"], profile=[], episodes=first["episodes"],
               pairs=second["rules"], extra=third["samples"], route_rules=rules)
    spend = sum(r["result"]["report"]["spent"] for r in first["observations"])
    receipt = dict(rules=rules, pair_rules=second["rules"], samples=third["outcomes"],
                   exposures=[16,12,24], spend=[spend,second["spend"],third["spend"]])
    return cfg, receipt, [first,second,third]


def release(history, now):
    latest, records = set(), []
    for when, edits, search in reversed(history):
        if when <= now and not latest & edits:
            records.insert(0,search)
        latest.update(edits)
    local = [item for s in records for item in s["lessons"]]
    return dict(local=local[-96:], recent=[s["chains"]["observed"] for s in records[-16:]],
                retired=sorted(forks.retired(local[-96:])))


def publish(case, edition, now, keys, later):
    env = judge.render(case, edition, *keys, now=now)
    if not later:
        return env, set(), 0
    # One firm extract joins the next signed snapshot for all entrants. Its
    # issuer cost is recorded separately even if requested on an earlier date.
    firm = [p for p in case["pages"] if p["firm"]]
    gift = firm[(edition//2-1) % len(firm)]
    ref = env["ids"][gift["name"]]
    packet = env["public"]
    packet["materials"].append(env["pool"][ref])
    body = packet["charter"]["body"]
    del body["catalog"][ref]
    packet["charter"] = judge.sign(keys[0], body)
    env["permit"]["available"].remove(ref)
    env["permit"]["capture_sha256"] = sha(dump(packet))
    return env, {ref}, gift["cost"]


@contextmanager
def worker(folder, cfg):
    with subprocess.Popen([sys.executable,"-IB","worker.py"],cwd=folder,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,
            user=65534,group=65534,extra_groups=[],env={"LANG":"C.UTF-8","HOME":str(folder),
            "PATH":"/usr/bin:/bin","OPENBLAS_NUM_THREADS":"1","HF_HUB_OFFLINE":"1"}) as proc:
        def send(text):
            proc.stdin.write(text+"\n")
            proc.stdin.flush()
        def read():
            signal.alarm(30)
            msg = proc.stdout.readline(2**22)
            assert msg, ("worker terminated",cfg["mode"],folder.name)
            return json.loads(msg)
        try:
            send(dump(cfg).decode())
            yield send, read
            assert proc.wait(timeout=5) == 0
        except BaseException:
            proc.kill()
            raise
        finally:
            signal.alarm(0)


def install(home, index, mode, original):
    folder = home / f"file{index}"
    folder.mkdir()
    shutil.copyfile(HERE/"worker.py",folder/"worker.py")
    if mode in account.OPPONENTS:
        for name in (*account.OPPONENTS[1:], "competitor"):
            shutil.copyfile(HERE/(name+".py"),folder/(name+".py"))
        shutil.copyfile(HERE.parent/"field_trial"/"native.py",folder/"native.py")
    target = folder / "export.csv"
    target.write_bytes(original)
    os.chown(target,65534,65534)
    os.chown(folder,65534,65534)
    return target


def recover(target, mode, ledger):
    if not ledger:
        return []
    heads = [head for head,raw in reversed(ledger)]
    checked = []
    with worker(target.parent, dict(mode=mode,restore=heads)) as (send, read):
        for head, before in reversed(ledger):
            kind, digest = read()
            assert kind == "undo" and digest == sha(before)
            assert target.read_bytes() == before
            checked.append(digest)
            send("checked")
    return checked


def deliver(target, grant, env, cfg, service):
    folder = target.parent
    (folder/"permit").write_bytes(dump(grant))
    (folder/"permit.clock").write_bytes(dump(grant["as_of"]))
    (folder/"book").write_bytes(dump(env["public"]))
    catalog = env["public"]["charter"]["body"]["catalog"]
    paid, delivered = [],set()
    spent = 0
    start = time.monotonic()
    with worker(folder, cfg) as (send,read):
        while True:
            kind, value = read()
            if kind == "result":
                break
            assert kind=="request" and value in grant["available"] and value not in paid
            spent += catalog[value]["cost"]
            paid.append(value)
            assert len(paid)<=grant["queries"] and spent<=grant["budget"]
            if catalog[value]["firm"] or service=="delivered":
                send(dump(env["pool"][value]).decode())
                delivered.add(value)
            else:
                send("null")
    elapsed = round(1000*(time.monotonic()-start))
    plan = value["plan"]
    assert plan["spent"]==spent and plan["queries"]==paid
    if cfg["mode"] in ("base","routes","prior_only","no_learning"):
        n = 0 if cfg["mode"] in ("prior_only","no_learning") else len(cfg["recent"])
        assert plan["search"]["routes"]["episodes"]==n
    assert (folder/"permit").read_bytes()==dump(grant)
    return plan, value["receipt"], delivered, dict(attempts=len(paid), spend=spent,
                  failures=len(paid)-len(delivered), elapsed_ms=elapsed)

def checkpoint(case, original, target, edited, env, given, service, plan, received, cost):
    released = received | given
    after = target.read_bytes()
    before = case["csv"].encode()
    refs = {n for n,ref in env["ids"].items() if ref in released}
    checked = judge.observe(case,env,released,dict(plan,native=None),after)
    account_ = account.inspect(case,original,before,after,plan["decisions"],refs,
                               edited,env["permit"]["effects"])
    assert checked["stats"]["verified"] == account_["counts"].get("verified",0)
    assert all(p["firm"] or service=="delivered" for p in case["pages"] if p["name"] in refs)
    assert sha(after)==account_["reader"]==checked["digest"]
    account_.update(cost=cost, received=sorted(received), plan=plan)
    return account_


def run(mode, workflow, service, cases, follow, keys, practice, home):
    history, files, observations = [],{},[]
    effects = ["fill","replace","clear","amend"]
    path = home / "policy.json"
    binding = dict(business="Customer",workflow=workflow,revision=1)
    rights = dict(binding,root=keys[0].public_key().public_bytes_raw().hex(),
                  reader="Dispatch", columns=sorted({c["column"] for c in cases}),
                  learn=mode not in ("prior_only","no_learning"), inspect=True,
                  effects=effects, expires=10000, retain=128)
    path.write_bytes(dump(rights))
    ledger = path.with_suffix(".receipts")
    ledger.write_bytes(b"[]")
    os.chown(ledger,65534,65534)
    os.chown(home,65534,65534)
    for i, (issue,late) in enumerate(zip(cases,follow,strict=True)):
        slot = i if workflow=="fresh" else 0
        original = issue["csv"].encode()
        if slot not in files:
            files[slot] = install(home,slot,mode,original), [], set(), original
        target, journal, edited, _ = files[slot]
        reading = dict(number=i+1)
        for step, (point, snapshot) in enumerate((("deadline",issue),("final",late))):
            now = 10 + 50*i + 25*step
            edition = 2*i + 1 + step
            when = 10 + 50*(i + (1 if i%5 else 3))
            before = target.read_bytes()
            case = dict(snapshot,csv=before.decode())
            review_answers.check(case)
            env,given,upstream = publish(case,edition,now,keys,step)
            stream = dict(binding,policy=str(path),event=f"Event{edition}",release=when)
            grant = dict(env["permit"], target=str(target),stream=stream,
                         previous=journal[-1][0] if journal else None)
            cfg = dict(practice, mode=mode,enrolled=True,**release(history,now))
            if mode in ("base","no_learning"):
                cfg["route_rules"] = []
            assert path.read_bytes()==dump(rights)
            plan, receipt, delivered, cost = deliver(target,grant,env,cfg,service)
            assert path.read_bytes()==dump(rights)
            cost.update(issued=upstream,grants=1,editions=1,receipts=int(bool(receipt)))
            reading[point] = checkpoint(case,original,target,edited,env,given,service,
                                        plan,delivered,cost)
            reading[point].update(grant=grant, receipt=receipt, charter=env["public"]["charter"])
            changes = {(slot,d["key"],case["column"]) for d in plan["decisions"]
                       if d["action"]=="repair"}
            assert bool(changes)==bool(receipt)==(before!=target.read_bytes())
            if receipt:
                journal.append((receipt,before))
                history.append((when,changes,plan["search"]))
            if mode=="routes" and practice["route_rules"]:
                # Remove only the practice transfer on the identical input, paid in
                # a separate copy. Its observation is never available for learning.
                ablation = dict(cfg,route_rules=[],enrolled=False)
                matched = judge.execute(case,env,service=="delivered",ablation,supplied=given)
                reading[point]["matched"] = matched
        observations.append(reading)
        if i%8==0:
            print(mode,i+1,reading["deadline"]["counts"],reading["final"]["counts"],flush=True)
    # Read all due fields once more before reversing any edit.
    for i, case in enumerate(cases):
        target = files[i if workflow=="fresh" else 0][0]
        head, *rows = account.read(target.read_bytes())
        pos = head.index(case["column"])
        assert [r[pos] for r in rows]==[r[3] for r in observations[i]["final"]["cells"]]
    recovery = {}
    for slot,(target,journal,_,original) in files.items():
        recovery[slot]=recover(target,mode,journal)
        assert target.read_bytes()==original
    return dict(restored=True,observations=observations,recovery=recovery,policy=rights)


def main():
    source, number, workflow, service, target, revision, kind = sys.argv[1:]
    assert os.geteuid()==0 and workflow in account.WORKFLOWS and service in account.SERVICES
    signal.signal(signal.SIGALRM, judge.alarm)
    HERE.parents[1].chmod(0o700)
    assert HERE.parents[1].stat().st_uid!=65534
    output=Path(target)
    output.touch(mode=0o600,exist_ok=False)
    os.umask(0o022)
    account.controls()
    family=json.loads(Path(source).read_bytes())[int(number)]
    cases=family["editions"]
    assert len(cases)==49
    if kind=="blind":
        assert len({c["csv"] for c in cases})==1
        late=family["late"]
        assert len(late)==49 and all(a["csv"]==b["csv"] for a,b in zip(cases,late))
    else:
        if workflow=="chain":
            cases=[cases[0]]*49
        late=cases
    if workflow=="chain":
        cases,late=chain(cases),chain(late)
    if kind=="rehearse":
        cases,late=cases[:3],late[:3]
    modes = account.ARMS if kind!="length" else ("routes","delivery")
    print("START",revision,number,workflow,service,kind,len(cases),flush=True)
    keys = Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()
    evidence=[]
    for i,pair in enumerate(zip(cases,late,strict=True)):
        for j,case in enumerate(pair):
            longitudinal.challenge_reader(case,review_answers.check)
            env=judge.render(case,2*i+j+1,*keys,now=10+50*i+25*j)
            audit=judge.audit(case,env)
            evidence.append(dict(env=env,audit=audit,case=case))
    print("REVIEWED",len(evidence),flush=True)
    cfg, practice, logs=curriculum()
    print("PRACTICE",practice["spend"],practice["rules"],flush=True)
    report=dict(revision=revision,index=[workflow,int(number),service],practice=practice,
                name=family["name"], inputs=evidence, complete=False,runs={})
    if number=="0" and workflow=="fresh" and service=="delivered":
        report["practice_records"]=logs
    output.write_bytes(dump(report))
    for mode in modes:
        start=time.monotonic()
        with tempfile.TemporaryDirectory(prefix="recipient-") as folder:
            record=run(mode,workflow,service,cases,late,keys,cfg,Path(folder))
        report["runs"][mode]=record
        print("RESTORED",mode,round(time.monotonic()-start,2),flush=True)
        output.write_bytes(dump(report))
    report["complete"]=True
    output.write_bytes(dump(report))


if __name__ == "__main__":
    main()
