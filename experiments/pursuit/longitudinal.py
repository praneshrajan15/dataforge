"""A paired, chronological test of acquisitions against independent CSV observations."""

import copy
import json
import os
import signal
import sys
from collections import Counter
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dataforge.evidence import forks, routes as policy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import contrast
import fourth
import judge
import series
import routes

MODES = ("pairs", "plain", "transfer_pairs", "full", "local", "transfer", "off", "native",
         "rival", "steward", "fixed")
CHALLENGE = ("routes", "base", "prior_only", "no_learning", "plain", "off", "defer",
             "pairs", "full", "native", "rival", "steward", "advocate", "fixed")
SCHEDULES = ("delivered", "outage")


def challenge_reader(case, check):
    """Ensure the independent reader detects altered answers before using a case."""
    check(case)
    candidates = []
    for key, answer in case["truth"].items():
        if answer is None:
            continue
        candidates = [None, dict(answer, value=answer["value"]+"X"),
                      dict(answer, channels=["Invented"]), dict(answer, support=[])]
        for changed in candidates:
            bad = copy.deepcopy(case)
            bad["truth"][key] = changed
            try:
                check(bad)
            except AssertionError:
                continue
            raise AssertionError(("accepted changed answer", key, changed))
        break
    assert candidates


def cost(record):
    report = record["report"]
    return Counter(record["stats"]) + Counter(
        attempts=len(report["queries"]), spend=report["spent"],
        failures=len(report["queries"])-len(record["released"]),
        elapsed_ms=record["elapsed_ms"], recovery_ms=record["recovery_ms"],
        recovered=int(record["restored"]), censored=report["search"]["chains"]["censored"])


def lesson(record):
    """Only a confirmed synthetic repair generates feedback, before lab cleanup."""
    if not record["restored"]:
        return [], []
    search = record["report"]["search"]
    return search["lessons"], search["chains"]["observed"]


def run(family, output, revision, number, compare=False):
    modes = CHALLENGE if compare else MODES
    from review_answers import check

    cases = family["editions"]
    assert os.geteuid() == 0 and len(cases) == 49
    signal.signal(signal.SIGALRM, judge.alarm)
    HERE.parents[1].chmod(0o700)
    output.touch(mode=0o600, exist_ok=False)
    os.umask(0o022)
    for case in cases:
        challenge_reader(case, check)
    print("REVIEW", number, len(cases), flush=True)
    train, paired = series.practice(), contrast.practice()
    extra = routes.practice() if compare else None
    if extra:
        extra["rules"] = policy.fit(extra["samples"])
        print("ROUTES", extra["rules"], extra["spend"], flush=True)
    print("TRAIN", paired["rules"], flush=True)
    root, desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    envs = [judge.render(c,i+1,root,desk) for i,c in enumerate(cases)]
    # Previously exposed regression cases always stay outside the scored chronology.
    replay = []
    for idx in (0,2):
        case = fourth.businesses()[idx]["editions"][0]
        env = judge.render(case,1,root,desk)
        runs = {}
        for mode in ("pairs","plain","rival","steward"):
            cfg = dict(mode=mode, history=train["traces"], profile=[], local=[], recent=[],
                       episodes=train["episodes"], pairs=paired["rules"])
            runs[mode] = judge.execute(case,env,False,cfg)
        replay.append(dict(case=case,env=env,runs=runs))
    nodes = []
    report = dict(revision=revision, number=number, family=family, envs=envs,
                  modes=modes, extra=extra, paired=paired, training=train, replay=replay,
                  files={p.name:judge.sha(p.read_bytes()) for p in
                         [*HERE.glob("*.py"),HERE.parent/"field_trial"/"native.py"]},
                  bounds=[judge.ceiling(c) for c in cases], observations=nodes)
    output.write_bytes(judge.dump(report))
    report["audit"] = [judge.audit(c,e) for c,e in zip(cases,envs,strict=True)]
    states = {}
    moves = {}
    try:
        for i,(case,env) in enumerate(zip(cases,envs,strict=True)):
            for schedule in SCHEDULES:
                ok = schedule=="delivered"
                bound = report["bounds"][i]["delivered_bound" if ok else "failure_bound"]
                for mode in (modes if (number+i+int(ok))%2 else modes[::-1]):
                    report["current"] = [i,schedule,mode]
                    # Withhold every fifth receipt for two extra exports. Never use
                    # another entrant's feedback, even for the same acquisition.
                    history = states.setdefault((mode,schedule),[])
                    available = [pair for j,pair in enumerate(history) if j%5 or j+3<=i]
                    prior = [e for events,_ in available for e in events]
                    recent = [g for events,g in available if events][-16:]
                    cfg = dict(mode=mode, profile=[], history=train["traces"], local=prior[-96:],
                               episodes=train["episodes"], recent=recent, pairs=paired["rules"],
                               retired=sorted(forks.retired(prior)))
                    if extra:
                        cfg.update(extra=extra["samples"], route_rules=extra["rules"])
                        if mode in ("base","prior_only","no_learning"):
                            cfg["mode"] = "routes"
                            if mode != "prior_only":
                                cfg["route_rules"] = []
                            if mode != "base":
                                cfg.update(local=[],recent=[],retired=[])
                    if mode=="transfer_pairs":
                        cfg.update(mode="pairs",local=[],recent=[],retired=[])
                    record = judge.execute(case,env,ok,cfg)
                    assert record["stats"].get("verified",0) <= bound
                    assert sum(record["stats"].get(k,0) for k in ("verified","holds"))==len(case["truth"])
                    observed = []
                    memory = judge.sha(judge.dump(cfg))
                    for page in [*record["report"]["queries"],None]:
                        state = i, memory, tuple(observed)
                        assert moves.setdefault(state,page)==page
                        observed.append((page,page in record["released"]))
                    node = dict(edition=i+1,mode=mode,schedule=schedule,memory=memory,
                                result=record, cost=cost(record))
                    nodes.append(node)
                    history.append(lesson(record))
                    if mode==("routes" if compare else "pairs"):
                        # An independent copy starts with exactly the same released history.
                        removal = judge.execute(case,env,ok,dict(cfg,route_rules=[]) if compare else dict(cfg,pairs=[]))
                        node.update(removal=removal, removal_cost=cost(removal))
            print("EXPORT", number, i+1, len(nodes),flush=True)
        del report["current"]
        report["prefixes"] = len(moves)
    finally:
        if "current" in report:
            print("FAILED",report["current"],flush=True)
        output.write_bytes(judge.dump(report))


if __name__=="__main__":
    source,number,output,revision,*variant=sys.argv[1:]
    run(json.loads(Path(source).read_bytes())[int(number)],Path(output),revision,int(number),variant==["routes"])
