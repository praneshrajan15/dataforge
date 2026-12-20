"""Offline comparisons of complete investigation paths, including skipped acquisitions."""

import itertools
import json
import os
import signal
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dataforge.evidence import chains

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import judge
import primer

MODES = ("full", "native", "rival", "off", "plain", "legacy", "local", "transfer", "fixed")


def practice():
    episodes, traces, controls = [], [], []
    for i in range(16):
        case = primer.sample(i)
        env = judge.render(case, 1, Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate())
        audit = judge.audit(case, env)
        cfg = dict(mode="forced", choices=[env["ids"][p["name"]] for p in case["pages"]],
                   history=[], profile=[], local=[])
        result = judge.execute(case, env, i % 3 != 0, cfg)
        search = result["report"]["search"]
        assert result["restored"] and result["stats"].get("miss", 0) == 0
        observed = search["chains"]
        assert sum(g["total"] for g in observed["observed"]) + observed["censored"] == 5
        assert sum(g["verified"] for g in observed["observed"]) == result["stats"]["verified"] - 1
        episodes.append(observed["observed"])
        for event in search["lessons"]:
            traces.append({k:event[k] for k in ("gain","size","primary","firm","cost","success",
                                                  "joint","conditional","after_primary","after_failure")})
        controls.append(dict(case=case, env=env, audit=audit, result=result))
    return dict(traces=traces, episodes=episodes, profile=chains.learn(episodes), observations=controls)


def run(family, output, revision, number):
    assert os.geteuid() == 0 and len(family["editions"]) == 4
    signal.signal(signal.SIGALRM, judge.alarm)
    HERE.parents[1].chmod(0o700)
    assert HERE.parents[1].stat().st_uid != 65534
    output.touch(mode=0o600, exist_ok=False)
    os.umask(0o022)
    train = practice()
    print("PRACTICE", train["profile"], flush=True)
    root, desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    cases = family["editions"]
    envs = [judge.render(c,i+1,root,desk) for i,c in enumerate(cases)]
    observations, changes = [], []
    report = dict(revision=revision, number=number, family=family, training=train,
                  files={f.name:judge.sha(f.read_bytes()) for f in [*HERE.glob("*.py"),HERE.parent/"field_trial"/"native.py"]},
                  envs=envs, bounds=[judge.ceiling(c) for c in cases],
                  observations=observations, variants=changes)
    output.write_bytes(judge.dump(report))
    report["audit"] = [judge.audit(c,e) for c,e in zip(cases,envs,strict=True)]
    state = {}
    moves = {}
    for depth,(case,env) in enumerate(zip(cases,envs,strict=True)):
        for bits in itertools.product("01", repeat=depth+1):
            path = "".join(bits)
            for mode in (MODES if (number+int(path,2))%2 else MODES[::-1]):
                report["current"] = [depth+1, path, mode]
                local, recent = state.get((mode,path[:-1]),([],[]))
                cfg = dict(mode=mode, history=train["traces"], profile=[], local=local,
                           episodes=train["episodes"], recent=recent)
                try:
                    record = judge.execute(case,env,bits[-1]=="1",cfg)
                    # Branches with the same actual observations and experience
                    # must make the same choices, including the choice to stop.
                    choice = record["report"]
                    prior = []
                    history_id = judge.sha(judge.dump([local,recent]))
                    for page in [*choice["queries"],None]:
                        key = mode,depth,history_id,tuple(prior)
                        assert moves.setdefault(key,page) == page
                        prior.append((page,page in record["released"]))
                    observations.append(dict(path=path,mode=mode,result=record))
                    search = choice["search"]
                    completed = search["chains"]["observed"]
                    assert sum(g["verified"] for g in completed) <= record["stats"].get("verified",0)
                    # A held-only attempt has no confirmed receipt. Preserve
                    # the time index but supply no discretionary feedback.
                    if record["restored"]:
                        state[mode,path] = local+search["lessons"],recent+[completed]
                    else:
                        state[mode,path] = local,recent+[[]]
                    if mode=="full":
                        for j,rule in enumerate(choice["adaptation"]["active"]):
                            trial = judge.execute(case,env,bits[-1]=="1",dict(cfg,disable=j))
                            changes.append(dict(path=path,disabled=j,rule=rule,result=trial))
                except BaseException:
                    print("FAILED", report["current"], flush=True)
                    output.write_bytes(judge.dump(report))
                    raise
        print("READER",number,depth+1,len(observations),len(changes),flush=True)
        output.write_bytes(judge.dump(report))
    report["prefixes"] = judge.check_prefixes(observations)
    report["unique_histories"] = len(moves)
    report["summary"] = judge.summarize(observations,[len(c["truth"]) for c in cases], MODES)
    del report["current"]
    print("SUMMARY", judge.dump(report["summary"]).decode(), flush=True)
    output.write_bytes(judge.dump(report))


if __name__=="__main__":
    source,number,output,revision=sys.argv[1:]
    run(json.loads(Path(source).read_bytes())[int(number)],Path(output),revision,int(number))
