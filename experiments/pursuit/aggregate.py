"""Summarize observed comparisons, with a business as the unit of comparison."""

import itertools
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean


def verified(entry):
    return entry["stats"].get("verified",0)


def describe(data):
    bounds=data["bounds"]
    nodes=data["observations"]
    full={n["path"]:n["result"] for n in nodes if n["mode"]=="full"}
    outcome=Counter()
    examples=[]
    for ablation in data["variants"]:
        path=ablation["path"]
        x=full[path]
        y=ablation["result"]
        outcome["tested"]+=1
        if x["report"]["queries"]!=y["report"]["queries"]:
            outcome["changes"]+=1
            delta=verified(x)-verified(y)
            outcome["better" if delta>0 else "worse" if delta<0 else "equal"]+=1
            if delta:
                examples.append(dict(path=path,rule=ablation["rule"],change=delta))
    controls=Counter()
    for edition in data["audit"]:
        controls.update(edition["setup"])
    costs={}
    for mode in data["summary"]:
        totals=Counter()
        for n in nodes:
            if n["mode"]!=mode:
                continue
            r=n["result"]
            totals["observed"]+=1
            totals["time_ms"]+=r["elapsed_ms"]
            totals["restore_ms"]+=r["recovery_ms"]
            totals["attempts"]+=len(r["report"]["queries"])
            totals["failed"]+=len(r["report"]["queries"])-len(r["released"])
            totals["cost"]+=r["report"]["spent"]
            totals["undos"]+=int(r["restored"])
            totals.update(r["stats"])
        costs[mode]=totals
    f=data["summary"]["full"]
    n=data["summary"]["native"]
    decision_counts=lambda attr:[bounds[0][attr],sum(b[attr] for b in bounds[1:])]
    ceilings=decision_counts("failure_bound")
    for record in data["summary"].values():
        assert record["first"]<=ceilings[0] and record["later"]<=ceilings[1]
    return dict(name=data["family"]["name"],controls=controls,obligations=decision_counts("obligations"),
                free=decision_counts("free"),supported=decision_counts("full"),ceilings=ceilings,
                all_delivered=decision_counts("delivered_bound"),
                gain=[f["first_rate"]-n["first_rate"],f["later_rate"]-n["later_rate"]],
                variants=outcome,effects=examples,costs=costs,
                prefixes=data["prefixes"],scores=data["summary"])


def compare(reports, control, metric):
    delta=[r["scores"]["full"][metric]-r["scores"][control][metric] for r in reports]
    sensitivity=[mean(rest) for rest in itertools.combinations(delta,len(delta)-1)] if len(delta)>1 else []
    return dict(mean=mean(delta),wins=sum(d>0 for d in delta),losses=sum(d<0 for d in delta),
                ties=delta.count(0),omit_one=sensitivity)


if __name__=="__main__":
    source,output,rev,expected=sys.argv[1:]
    reports=[]
    prior=None
    for i in range(int(expected)):
        data=json.loads((Path(source)/f"business-{i}.json").read_bytes())
        assert data["revision"]==rev and data["number"]==i
        shared=(data["files"],data["training"]["traces"],data["training"]["profile"],
                data["training"].get("episodes"))
        assert prior is None or prior==shared
        prior=shared
        result=describe(data)
        print("FAMILY",result["name"],result["gain"],result["variants"])
        reports.append(result)
    comparison={m:{s:compare(reports,m,s) for s in ("first_rate","later_rate")}
                for m in reports[0]["scores"] if m!="full"}
    print("PAIRED",comparison["native"])
    if "rival" in comparison:
        print("RIVAL",comparison["rival"])
    Path(output).write_text(json.dumps(dict(revision=rev,comparison=comparison,businesses=reports),
                                      sort_keys=True,indent=2,allow_nan=False)+"\n")
