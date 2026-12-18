"""Replay the draw independently of the contestants, including source and policy identity."""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import judge
from publisher_rules import Publisher
from replay import ARMS, ROSTER, require, unpack



def check_draw(identity, path, totals, by_family):
    _, seed, *_ = path.read_text(encoding="utf-8-sig").splitlines()[-1].split()
    generated = Publisher(seed,*identity,prose,False)
    cases = generated.private
    for n, c in cases.items():
        original = generated.history[n]
        require(judge.historical(dict(c,rows=original,basis=None))==
                [r["reported"] for r in original],"historical answer leakage")
    direct = [c for n,c in cases.items() if generated.families[n-1]=="direct"]
    left,right = direct
    for k in ("fields","scales","rows","effective","factor","waiver"):
        require(left[k]==right[k],"unmatched paired counterfactual")
    require(left["basis"]!=right["basis"] and judge.reference(left)!=judge.reference(right),
            "ineffective counterfactual")
    # A fresh XLSX build has different ZIP times and therefore a different chain.
    # The detached signature audit verifies the original chain separately.
    for arm,record in unpack(path,identity).items():
        group = identity[-1]+"-"+arm
        scores = totals[group]
        attempts = dict(record["attempts"])
        observations = {(n,k):w["body"]["at"] for n,k,_,w in record["receipts"]}
        decisions = dict(record["impact"])
        for n,packet in record["cases"]:
            case = packet["body"]
            require(cases[n].keys()==case.keys() and all(
                case[k]==v for k,v in cases[n].items() if k not in {"previous","edition"}),
                "signed case differs from committed draw")
            family = generated.families[n-1]
            count = by_family[group][family]
            decision = attempts[n]["decision"]
            if arm=="engine" and path.parent.name=="combined":
                readers = {k:t for (r,k),t in observations.items() if r==n}
                due = case["at"]+8
                print("MIXED_READER",json.dumps({
                    "installation":"-".join(identity),"revision":n,"family":family,
                    "edition":case["edition"],"observed":readers,"deadline":due,
                    "recovered_late":[k for k,t in readers.items() if t>due],
                    "impact":decisions[n],"amounts":decision["values"],
                    "missing":decision["missing"],"reads":len(case["reads"])
                },sort_keys=True))
            exact = not decision["missing"]
            timely = all(t<=case["at"]+8 for (r,_),t in observations.items() if r==n)
            for c in (scores,count):
                c["editions"] += 1
                c["exact_on_time"] += exact and timely
                c["exact_recovered"] += exact and not timely
                c["uncertain"] += not exact
                c["reads"] += len(case["reads"])
                c.update("decision_"+outcome for outcome in decisions[n].values())
                for row in case["rows"]:
                    low,high = decision["values"][row["key"]]
                    if low!=high:
                        c["unsettled"] += 1
                    elif low==row["gross"]:
                        c["unchanged"] += 1
                    else:
                        c["adjusted"] += 1
        a,b = (attempts[n]["decision"] for n in (8,9))
        require(a["rules"]==b["rules"] and a["values"].keys()==b["values"].keys() and
                sorted(b["values"][k][0]-v[0] for k,v in a["values"].items())==[0,0,0,1,11],
                "incorrect changed-input refresh")
    return seed


if __name__=="__main__":
    root = Path(__file__).parent
    if sys.argv[1] in {"repeat","third"}:
        if sys.argv[1]=="repeat":
            from second import prose
            prior = "regression.json"
        else:
            from third import prose
            prior = "third.json"
        root = root/sys.argv[1]
        roster = json.loads((root.parents[1]/"rule_discovery"/prior).read_text())
        for identity in ROSTER:
            last = (root/("-".join(identity)+".txt")).read_text().splitlines()[-1]
            require(last.split()[1]==roster[" ".join(identity)],"different repeated draw")
    elif sys.argv[1]=="combined":
        from combined import prose
        root = root/"combined"
    else:
        from unseen import prose
    totals = defaultdict(Counter)
    by_family = defaultdict(lambda:defaultdict(Counter))
    draws = {check_draw(i,root/("-".join(i)+".txt"),totals,by_family) for i in ROSTER}
    require(len(draws)==len(ROSTER),"reused draw")
    for level in ("bare","glossary"):
        require(all(totals[level+"-"+arm]==totals[level+"-engine"] for arm in ARMS),
                "different business outcomes")
    for group in sorted(totals):
        print("SCORE",group,json.dumps(totals[group],sort_keys=True))
        print("FAMILIES",group,json.dumps(by_family[group],sort_keys=True))
