"""Controlled deviations in disclosed exports. These runs are diagnostic only."""

import json
import os
import signal
import sys
from collections import Counter
from pathlib import Path


def run(family, number, output, revision):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    import judge
    from longitudinal import challenge_reader, cost, lesson
    from review_answers import check

    assert os.geteuid() == 0 and len(family["editions"]) == 49
    signal.signal(signal.SIGALRM, judge.alarm)
    here.parents[1].chmod(0o700)
    output.touch(mode=0o600, exist_ok=False)
    os.umask(0o022)
    root, desk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    observations = []
    result = dict(revision=revision, number=number, name=family["name"],
                  observations=observations, inputs=[])
    histories = {(ok, mode): [] for ok in (False, True) for mode in ("plain", "defer")}
    try:
        for i, case in enumerate(family["editions"]):
            challenge_reader(case, check)
            env = judge.render(case, i + 1, root, desk)
            result["inputs"].append(dict(case=case, env=env, audit=judge.audit(case, env)))
            for ok in (False, True):
                node = dict(edition=i + 1, delivered=ok, rows=len(case["truth"]), runs={})
                observations.append(node)
                runs = node["runs"]

                def play(label, mode, source, **extra):
                    # Only the plain and deferred trajectories can feed later exports.
                    prior = [event for j, events in enumerate(histories[ok, source])
                             if j % 5 or j + 3 <= i for event in events][-96:]
                    cfg = dict(mode=mode, history=[], profile=[], episodes=[], local=prior, **extra)
                    record = judge.execute(case, env, ok, cfg)
                    costs = cost(record)
                    assert costs["verified"] + costs["holds"] == node["rows"]
                    runs[label] = dict(cost=costs, record=record, prior=judge.sha(judge.dump(prior)))
                    return record["report"]["queries"]

                a = play("plain", "plain", "plain")
                b = play("off", "off", "plain")
                play("matched", "defer", "plain")
                play("defer", "defer", "defer")
                if a != b:
                    k = next((j for j, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                    c = play("once", "once", "plain", at=k)
                    assert a[:k] == b[:k] == c[:k] and c[:k + 1] == b[:k + 1]
                    node["fork"] = k
                else:
                    assert runs["plain"]["record"]["digest"] == runs["off"]["record"]["digest"]
                assert len({v["prior"] for key, v in runs.items() if key != "defer"}) == 1
                for mode in ("plain", "defer"):
                    histories[ok, mode].append(lesson(runs[mode]["record"])[0])
            print("checked", number, i + 1, flush=True)
        result["complete"] = True
    finally:
        output.write_bytes(judge.dump(result))


def summarize(report):
    nodes = report["observations"]
    assert report["complete"] and len(nodes) == 98
    assert {(n["edition"], n["delivered"]) for n in nodes} == {
        (e, s) for e in range(1, 50) for s in (False, True)
    }
    stats = {}
    forks = []
    for node in nodes:
        table = stats.setdefault("delivered" if node["delivered"] else "outage", {})
        base = node["runs"]["plain"]
        entry = dict(edition=node["edition"], delivered=node["delivered"], at=node.get("fork"))
        names = {v: k for k, v in report["inputs"][node["edition"]-1]["env"]["ids"].items()}
        for label, arm in node["runs"].items():
            t = table.setdefault(label, Counter())
            t.update(arm["cost"])
            record = arm["record"]
            pages = record["report"]["queries"]
            diff = arm["cost"].get("verified", 0) - base["cost"].get("verified", 0)
            t.update(copies=1, rows=node["rows"], delta=diff, wins=int(diff > 0),
                     losses=int(diff < 0), changed=int(pages != base["record"]["report"]["queries"]),
                     reader_change=int(record["digest"] != base["record"]["digest"]))
            entry[label] = dict(pages=[names[p] for p in pages], delta=diff,
                                verified=arm["cost"].get("verified", 0), spend=arm["cost"]["spend"])
        if "fork" in node:
            forks.append(entry)
    print(report["name"], stats, flush=True)
    return dict(name=report["name"], schedules=stats, forks=forks)


if __name__ == "__main__":
    source, second, third, fourth = sys.argv[1:]
    if Path(source).is_dir():
        assert int(fourth) == 4
        reports = []
        for index in range(4):
            item = json.loads((Path(source) / f"business-{index}.json").read_bytes())
            assert item["revision"] == third and item["number"] == index
            reports.append(summarize(item))
        Path(second).write_text(json.dumps(dict(revision=third, businesses=reports),
                                          indent=2, sort_keys=True, allow_nan=False))
    else:
        index = int(second)
        run(json.loads(Path(source).read_bytes())[index], index, Path(third), fourth)
