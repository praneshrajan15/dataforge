"""Render signed, offline environments and adjudicate outcomes outside both workers."""

import csv
import hashlib
import io
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from dataclasses import replace

from dataforge.evidence.authority import admit
from dataforge.evidence.coverage import check_catalog
from dataforge.evidence.decision import decide
from dataforge.evidence.documents import index
from dataforge.evidence.strategy import discover, evaluate

HERE = Path(__file__).resolve().parent
MODES = ("full", "native", "off", "frequency", "local", "transfer", "fixed")


def dump(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sign(key, body):
    return dict(body=body, signature=key.sign(dump(body)).hex())


def table(raw):
    return list(csv.DictReader(io.StringIO(raw, newline=""), strict=True))


def render(case, edition, root, desk, now=10):
    rows = table(case["csv"])
    col, key = case["column"], case["key"]
    assert len(rows) == len(case["truth"]) and set(case["truth"]) == {r[key] for r in rows}
    pin = root.public_key().public_bytes_raw().hex()
    issuer = desk.public_key().public_bytes_raw().hex()
    current = dict(as_of=now, edition=edition, column=col, reader="Dispatch")
    confidential = {p["name"]: p for p in case["pages"]}
    texts = {**case["visible"], **{name: p["text"] for name, p in confidential.items()}}
    assert len(texts) == len(case["visible"]) + len(case["pages"])
    assert 3<=len(confidential)<=6 and sum(not p["firm"] for p in case["pages"]) == 1
    assert 2<=case["queries"]<=5 and 2<=case["budget"]<=5
    assert all(1<=p["cost"]<=3 for p in confidential.values())
    signed = {name: sign(desk, dict(name=name, issuer=issuer, text=text, reader="Dispatch",
                                     column=col, recorded=now-1, edition=edition)) for name, text in texts.items()}
    ids = {name: sha(dump(p["body"])) for name,p in signed.items()}
    charter = [f"Identify records by {key} and date them by {case['day']}.",
               f"{issuer} may issue notices, history, readings, calibrations, decisions through {now+30}."]
    for reg, names in case["registers"].items():
        assert all(texts[n].startswith(f"Decisions for {reg}\n") for n in names)
        members = ", ".join(sorted(ids[n] for n in names)) or "none"
        charter.append(f"All {reg} decisions must be registered here. Through {now} we recorded {members}.")
    primary = sorted(ids[n] for n in texts if not texts[n].startswith("Decisions for "))
    catalog = {ids[n]: {k:p[k] for k in ("scope","cost","firm")} for n,p in confidential.items()}
    anchors = [{k:v for k,v in r.items() if k != col} for r in rows]
    book = sign(root,dict(**current, anchors=sha(dump(anchors)), catalog=catalog,
                          files=primary, text="\n".join(charter)))
    public = dict(charter=book,materials=[signed[n] for n in sorted(case["visible"])])
    permit = dict(**current,v=2, root=pin, effects=["fill","replace","clear","amend"],
                  available=sorted(catalog),queries=case["queries"],budget=case["budget"],
                  source_sha256=sha(case["csv"].encode()), capture_sha256=sha(dump(public)),
                  limit=64, previous=None,expires=now+20)
    return dict(public=public, permit=permit, ids=ids, pool={ids[n]:signed[n] for n in confidential})


def required(case, row, truth):
    # Author-specified witnesses plus a separate conservative partition calculation.
    needs={n for channel in truth["channels"] for n in case["registers"][channel]}
    needs.update(n for n, _ in truth["support"] if n not in case["visible"])
    for p in case["pages"]:
        if not p["text"].startswith("Decisions for ") and not any(
                row[k] and row[k] != v for k,v in p["scope"].items()):
            needs.add(p["name"])
    return needs


def ceiling(case):
    # A hindsight bound using the author's facts, never a policy available to a worker.
    sets=[required(case, r, t) for r in table(case["csv"])
          if (t := case["truth"][r[case["key"]]]) is not None]
    def count(names):
        return sum(s <= names for s in sets)
    def best(ok):
        return max(count({p["name"] for p in group}) for n in range(case["queries"]+1)
                   for group in itertools.combinations([p for p in case["pages"] if ok or p["firm"]], n)
                   if sum(p["cost"] for p in group) <= case["budget"])
    return dict(obligations=len(case["truth"]), free=count(set()), full=len(sets),
                delivered_bound=best(True), failure_bound=best(False))


def audit(case, env):
    """Separate full-evidence diagnostic. No results or row labels go to workers."""
    rows = table(case["csv"])
    column = case["column"]
    packet = dict(env["public"],materials=env["public"]["materials"]+list(env["pool"].values()))
    cap = admit(env["permit"],dump(packet),partial=True)
    facts = index(cap,column,list(rows[0]),env["permit"]["as_of"])
    check_catalog(packet,env["permit"],cap,list(rows[0]),facts)
    changes = {}
    held = Counter()
    for row in rows:
        key = row[case["key"]]
        truth = case["truth"][key]
        day = int(row[case["day"]])
        claim = decide(facts,row,day,column)
        if truth is None:
            assert claim["action"]=="hold", (key,claim)
            held[claim["reason"]]+=1
            continue
        assert claim["action"]!="hold" and claim["new"]==truth["value"],(key,claim,truth)
        assert truth["channels"]==claim["channels"]
        lost=[]
        for name,line in truth["support"]:
            origin=env["ids"][name]
            assert [origin,line] in claim["citations"], (key,name,line,claim)
            ablated=replace(facts,facts=[f for f in facts.facts if (f.origin,f.line)!=(origin,line)])
            after=decide(ablated,row,day,column)
            if (after["action"],after["new"])!=(claim["action"],claim["new"]):
                lost.append([name,line])
        changes[key]=lost
    return dict(changed_without=changes,unresolved=held,
                setup=dict(documents=len(cap.documents),protected_rows=len(rows),
                           clauses=len(facts.facts),registers=len(cap.closures),
                           controls=len(env["pool"]),bytes=len(dump(packet))))


def observe(case, env, released, report, data):
    actual=list(csv.reader(io.StringIO(data.decode(),newline=""),strict=True))
    original=list(csv.reader(io.StringIO(case["csv"],newline=""),strict=True))
    assert len(actual)==len(original) and original[0]==actual[0]
    lookup={ref:n for n,ref in env["ids"].items()}
    available={lookup[k] for k in released}
    stats=Counter()
    position=original[0].index(case["column"])
    key=original[0].index(case["key"])
    for i, (old,new,claim) in enumerate(zip(original[1:],actual[1:],report["decisions"],strict=True)):
        assert old[:position]+old[position+1:]==new[:position]+new[position+1:]
        label=old[key]
        assert claim["key"]==label and claim["new"]==new[position] and claim["old"]==old[position]
        truth=case["truth"][label]
        ready=truth is not None and required(case,dict(zip(original[0],old)),truth)<=available
        if report["native"] is not None:
            other=report["native"][i]
            if (claim["action"],claim["new"]) != (other["action"],other["new"]):
                stats["native_disagreement"]+=1
        if claim["action"]=="hold":
            assert new==old
            stats["holds"]+=1
            if ready:
                stats["miss"]+=1
            continue
        assert ready and new[position]==truth["value"], (label,claim,truth,available)
        assert claim["channels"]==truth["channels"]
        assert claim["action"]==("preserve" if old==new else "repair")
        for name,line in truth["support"]:
            assert [env["ids"][name],line] in claim["citations"],(label,name,line,claim)
        for ref,line in claim["citations"]:
            name=lookup[ref]
            text=case["visible"].get(name)
            if text is None:
                assert name in available
                text=env["pool"][ref]["body"]["text"]
            lines=text.splitlines()
            if text.startswith("Decisions for "):
                lines=lines[1:]
            assert (1 if text.startswith("From ") else 2)<=line<=len(lines)
        stats[claim["action"]]+=1
        stats["verified"]+=1
    return dict(stats=stats,digest=sha(data))


def execute(case, env, ok, cfg, *, supplied=frozenset(), retain=False):
    catalog=env["public"]["charter"]["body"]["catalog"]
    attempts,delivered=[],set()
    cost=0
    with tempfile.TemporaryDirectory(prefix="consumer-") as root:
        os.chmod(root,0o711)
        folder=Path(root)/"workspace"
        folder.mkdir()
        target=folder/"export.csv"
        target.write_bytes(case["csv"].encode())
        (folder/"permit").write_bytes(dump(dict(env["permit"],target=str(target))))
        (folder/"permit.clock").write_bytes(dump(env["permit"]["as_of"]))
        (folder/"book").write_bytes(dump(env["public"]))
        shutil.copyfile(HERE/"worker.py", folder/"worker.py")
        if cfg["mode"] in ("native", "rival", "steward", "advocate"):
            if cfg["mode"] == "advocate":
                shutil.copyfile(HERE/"advocate.py",folder/"advocate.py")
            if cfg["mode"] in ("advocate", "steward"):
                shutil.copyfile(HERE/"steward.py",folder/"steward.py")
            if cfg["mode"] in ("rival", "steward", "advocate"):
                shutil.copyfile(HERE/"rival.py",folder/"rival.py")
            shutil.copyfile(HERE/"competitor.py",folder/"competitor.py")
            shutil.copyfile(HERE.parent/"field_trial"/"native.py",folder/"native.py")
        os.chown(target,65534,65534)
        os.chown(folder,65534,65534)
        start=time.monotonic()
        with subprocess.Popen([sys.executable,"-IB","worker.py"],cwd=folder,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,
                user=65534,group=65534,extra_groups=[],env={"LANG":"C.UTF-8","HOME":str(folder),
                "PATH":"/usr/bin:/bin","OPENBLAS_NUM_THREADS":"1","HF_HUB_OFFLINE":"1"}) as proc:
            def send(obj):
                proc.stdin.write(obj+"\n")
                proc.stdin.flush()
            def recv():
                msg=proc.stdout.readline(2**22)
                assert msg, "worker terminated"
                return json.loads(msg)
            signal.alarm(30)
            try:
                send(dump(cfg).decode())
                while True:
                    kind,value=recv()
                    if kind=="reader":
                        break
                    assert kind=="request" and value in catalog and value not in attempts
                    attempts.append(value)
                    cost+=catalog[value]["cost"]
                    assert len(attempts)<=case["queries"] and cost<=case["budget"]
                    if ok or catalog[value]["firm"]:
                        delivered.add(value)
                        send(dump(env["pool"][value]).decode())
                    else:
                        send("null")
                elapsed=round(1000*(time.monotonic()-start))
                assert value["queries"]==attempts and value["spent"]==cost
                record=observe(case,env,delivered | supplied,value,target.read_bytes())
                if retain:
                    record["csv"] = target.read_bytes().decode()
                signal.alarm(30)
                recover=time.monotonic()
                send("recover")
                kind,undone=recv()
                assert kind=="restored" and target.read_bytes()==case["csv"].encode()
                assert proc.wait(timeout=5)==0
                record.update(elapsed_ms=elapsed,recovery_ms=round(1000*(time.monotonic()-recover)),
                              restored=undone, released=sorted(delivered), report=value)
                return record
            except BaseException:
                proc.kill()
                print("INTERRUPTED",cfg["mode"],attempts,flush=True)
                raise
            finally:
                signal.alarm(0)

def exercise(i):
    # Development inputs are separate from scored businesses. Switch both
    # which page may fail and which page has a useful current assignment.
    h="from,until,zone,bay\n"
    pages=[dict(name=name,text=h+f"1,{9 if (j+i)%3 else 4},{z},{value}\n",
                cost=1,firm=j!=i%3,scope={"zone":z})
           for j,(name,z,value) in enumerate([("North","U","B"),("East","V","C"),("South","W","D")])]
    policy="\n".join(f"From 1 until 9 for zone={z}, take bay from {name}."
                     for z,name in zip("UVW",["North","East","South"]))
    records=[("k","U"),("w","U"),("c","V"),("s","W")]
    truth={}
    for key,z in records:
        j="UVW".index(z)
        truth[key]=None if (j+i)%3==0 else dict(value="BCD"[j],channels=[],
                            support=[["Board",j+1],[pages[j]["name"],2]])
    return dict(key="id",day="day",column="bay",budget=3,queries=3,pages=pages,registers={},
                visible={"Board":policy},truth=truth,
                csv="id,day,zone,bay\n"+"".join(f"{key},5,{z},\n" for key,z in records))


def practice():
    history=[]
    observations=[]
    for i in range(9):
        case=exercise(i)
        env=render(case,1,Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate())
        result=execute(case,env,bool(i%2),dict(mode="forced",choices=[env["ids"][p["name"]] for p in case["pages"]],
                                               history=[],profile=[],local=[]))
        history.extend(result["report"]["search"]["lessons"])
        observations.append(dict(case=case,env=env,result=result))
    # The shared prior contains only structural buckets, shuffled within
    # training and validation sets. No page identity, issuer or answer.
    summaries=[{k:int(min(e[k],3)) if k in ("gain","size") else e[k]
                for k in ("gain","size","primary","firm","cost","success","joint","conditional",
                          "after_primary","after_failure")} for e in history]
    cut=len(summaries)*2//3
    summaries=sorted(summaries[:cut],key=dump)+sorted(summaries[cut:],key=dump)
    return dict(traces=summaries, profile=discover(summaries), review=evaluate(summaries), observations=observations)


def summarize(nodes, total, modes=MODES):
    result={}
    for mode in modes:
        by_path={n["path"]:n["result"] for n in nodes if n["mode"]==mode}
        if len(by_path)!=30:
            raise ValueError("incomplete observations")
        def count(path):
            return by_path[path]["stats"].get("verified",0)
        first=[count(path) for path in ("0","1")]
        later=[sum(count(path[:n]) for n in (2,3,4)) for path in by_path if len(path)==4]
        all_replies=[by_path["1"*n] for n in range(1,5)]
        r=Counter()
        for rec in all_replies:
            r.update(rec["stats"])
            r["undos"]+=int(rec["restored"])
            r["attempts"]+=len(rec["report"]["queries"])
            r["cost"]+=rec["report"]["spent"]
        result[mode]=dict(first=min(first),later=min(later),first_rate=min(first)/total[0],
                          later_rate=min(later)/sum(total[1:]),first_balanced=sum(first)/2,
                          later_balanced=sum(later)/16,delivered=r,
                          ms=sum(x["elapsed_ms"] for x in all_replies),
                          branches_with_miss=sum(bool(n["stats"].get("miss")) for n in by_path.values()),
                          parity_differences=sum(n["stats"].get("native_disagreement",0) for n in by_path.values()))
    return result


def check_prefixes(nodes):
    # A hidden failure may not affect any choice until that attempt returns.
    moves={}
    for node in nodes:
        mode,path=node["mode"],node["path"]
        prior=[]
        queries=node["result"]["report"]["queries"]
        for page in [*queries,None]:
            state=(mode,path[:-1],tuple(prior))
            assert moves.setdefault(state,page)==page, (state,page)
            prior.append((page,page in node["result"]["released"]))
    return len(moves)


def alarm(*_):
    raise TimeoutError("worker deadline")


def run(family, output, revision, number):
    assert os.geteuid()==0 and len(family["editions"])==4
    signal.signal(signal.SIGALRM,alarm)
    HERE.parents[1].chmod(0o700)
    assert HERE.parents[1].stat().st_uid!=65534
    output.touch(mode=0o600,exist_ok=False)
    os.umask(0o022)
    training=practice()
    root,desk=Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()
    cases=family["editions"]
    envs=[render(c,i+1,root,desk) for i,c in enumerate(cases)]
    observations=[]
    report=dict(revision=revision,number=number,family=family,training=training,
                files={f.name:sha(f.read_bytes()) for f in [*HERE.glob("*.py"),HERE.parent/"field_trial"/"native.py"]},
                envs=envs,bounds=[ceiling(c) for c in cases],observations=observations)
    output.write_bytes(dump(report))
    report["audit"]=[audit(c,e) for c,e in zip(cases,envs,strict=True)]
    checkpoints={}
    variants=[]
    report["variants"]=variants
    try:
        for depth,(case,env) in enumerate(zip(cases,envs,strict=True)):
            for bits in itertools.product("01",repeat=depth+1):
                path="".join(bits)
                for mode in (MODES if (number+int(path,2))%2 else MODES[::-1]):
                    local=checkpoints.get((mode,path[:-1]),[]) if mode in ("full","local","native") else []
                    cfg=dict(mode=mode,history=training["traces"] if mode in ("full","native") else [],
                             profile=training["profile"] if mode in ("full","transfer") else [],local=local)
                    res=execute(case,env,path[-1]=="1",cfg)
                    observations.append(dict(path=path,mode=mode,result=res))
                    checkpoints[mode,path]=local+res["report"]["search"]["lessons"]
                    if mode=="full":
                        review=evaluate(cfg["history"]+local)
                        events=res["report"]["search"]["lessons"]
                        for j,rule in enumerate(res["report"]["search"]["rules"]):
                            if any(j in ev["matches"] for ev in events):
                                trial=execute(case,env,path[-1]=="1",dict(cfg,disabled=j))
                                variants.append(dict(path=path,disabled=j,rule=rule,
                                                     review=review,result=trial))
            print("READER",number,depth+1,len(observations),flush=True)
            output.write_bytes(dump(report))
    except BaseException:
        report["stopped"]=dict(edition=depth+1,branch=path,mode=mode)
        output.write_bytes(dump(report))
        raise
    report["prefixes"]=check_prefixes(observations)
    report["summary"]=summarize(observations,[len(c["truth"]) for c in cases])
    print("SUMMARY",dump(report["summary"]).decode(),flush=True)
    output.write_bytes(dump(report))


if __name__=="__main__":
    source,number,output,revision=sys.argv[1:]
    run(json.loads(Path(source).read_bytes())[int(number)],Path(output),revision,int(number))
