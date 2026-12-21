"""Exercise a one-request fork in separate, metered synthetic installations."""

import json
import os
import signal
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import judge
from dataforge.evidence import forks


def fixture(i, reverse=False):
    """A measurement competes with an assignment or a completed election register."""
    election = bool(i % 2)
    valid = election != reverse
    name = ["North", "West", "South", "East"][i % 4]
    basis = ["Stone", "Brick", "Clay"][i % 3]
    raw = 2 + i
    result = f"{raw * 6}.0"
    pages = []

    def add(n, text, region=None, firm=True):
        pages.append(dict(name=n, text=text, scope={"region":region} if region else {},
                          cost=1, firm=firm))

    add(name, f"from,until,region,instrument,lot,unit,raw,rate\n1,9,A,k,r,kg,{raw},3\n", "A")
    add("Check", "from,until,region,instrument,lot,unit,factor,uncertainty,tolerance,places\n"
        f"1,9,A,k,r,kg,2,{1 if valid else 6},3,1\n", "A")
    add("Open", "from,until,region,bay\n1,9,C,NA\n", "C", False)
    rules = [f"From 1 until 8 for region=A, calculate bay in kg from {name}.",
             "From 1 until 8 for region=C, take bay from Open."]
    registers = {}
    end = 4 if valid else 9
    if election:
        registers["visit"] = [basis]
        rules.append("From 1 until 8 for region=B, bay is optional unless visit.")
        add(basis, f"Decisions for visit\nfrom,until,id,bay\n1,{end},u,E\n1,{end},v,E\n")
    else:
        rules.append(f"From 1 until 8 for region=B, take bay from {basis}.")
        add(basis, f"from,until,region,bay\n1,{end},B,E\n", "B")

    def answer(v, line, sources, channels=()):
        return dict(value=v, channels=list(channels), support=[["Notice",line],*sources])

    truth = {"c":answer("NA",2,[["Open",2]])}
    rows = ["c,5,C,Old"]
    for k in "abd":
        rows.append(f"{k},5,A,{result if k=='a' else 'Old'}")
        truth[k] = answer(result,1,[[name,2],["Check",2]]) if valid else None
    for j,k in enumerate("uv"):
        rows.append(f"{k},5,B,Old")
        truth[k] = None if valid else answer("E",3,[[basis,2+j*election]],registers)
    if i % 3:
        rows.reverse()
        pages.reverse()
    case = dict(key="id", day="day", column="bay", queries=3, budget=3,
                csv="id,day,region,bay\n"+"\n".join(rows)+"\n", visible={"Notice":"\n".join(rules)},
                pages=pages, registers=registers, truth=truth)
    return case, [name, "Open"], ["Check", basis]


def compare(i, reverse=False, advice=None):
    case, prefix, ends = fixture(i, reverse)
    env = judge.render(case, i+1, Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate())
    audit = judge.audit(case, env)
    paid = [env["ids"][n] for n in prefix]
    records = {}
    for label in ["stop", *ends, "plain"] + (["learned"] if advice else []):
        choices = paid + ([env["ids"][label]] if label in ends else [])
        cfg = dict(mode="prefix" if label in ("plain","learned") else "forced", choices=choices,
                   pairs=advice if label=="learned" else [],
                   history=[], profile=[], local=[])
        result = judge.execute(case, env, True, cfg)
        assert result["restored"] and result["report"]["queries"][:2] == paid
        assert not result["stats"].get("miss")
        records[label] = result
    totals = {k:r["stats"]["verified"] for k,r in records.items()}
    print("FORK", i, reverse, totals, flush=True)
    assert totals["stop"] == 1 and sorted(totals[n] for n in ends)[0] == 1
    return dict(case=case, env=env, audit=audit, records=records, ends=ends, totals=totals)


def practice():
    trials = [compare(i) for i in range(12)]
    samples = []
    for i, trial in enumerate(trials):
        score = trial["totals"]
        a, b = trial["ends"]
        samples.append({"measured":score[a]-score["stop"],
                        "register" if i%2 else "lookup":score[b]-score["stop"]})
    rules = forks.fit(samples)
    assert len(rules)==2
    spend = sum(r["report"]["spent"] for t in trials for r in t["records"].values())
    return dict(samples=samples, rules=rules, trials=trials, spend=spend)


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, judge.alarm)
    HERE.parents[1].chmod(0o700)
    output = Path(sys.argv[3])
    output.touch(mode=0o600, exist_ok=False)
    os.umask(0o022)
    train = practice()
    controls = [compare(i, flip, train["rules"]) for flip in (False, True) for i in (12,13)]
    output.write_bytes(judge.dump(dict(revision=sys.argv[4], controls=controls, training=train)))
    assert [t["totals"]["plain"] for t in controls] == [1,4,4,1]
    assert [t["totals"]["learned"] for t in controls] == [3,4,1,1]
    assert controls[2]["records"]["learned"]["report"]["search"]["lessons"][-1]["pair_miss"]
