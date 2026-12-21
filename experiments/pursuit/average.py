"""Report matched coverage by business, including all open rows."""

import itertools
import json
import statistics
import sys
from collections import Counter
from pathlib import Path


def total(values):
    result = Counter()
    for value in values:
        result.update(value)
    return result


def summarize(d):
    nodes = d["observations"]
    modes = d["modes"]
    schedules = ("delivered","outage")
    assert len(nodes)==len(modes)*98
    assert {(n["mode"],n["edition"],n["schedule"]) for n in nodes} == set(
        itertools.product(modes, range(1,50), schedules))
    leader = "routes" if d.get("extra") else "pairs"
    setup = total(a["setup"] for a in d["audit"])
    practice = d["training"]["observations"]
    practice_cost = sum(r["result"]["report"]["spent"] for r in practice)
    replay = [{k:v["stats"].get("verified",0) for k,v in r["runs"].items()} for r in d["replay"]]
    report = dict(name=d["family"]["name"],setup=setup,route_spend=(d.get("extra") or {}).get("spend",0),practice_spend=practice_cost,
                  comparison_spend=d["paired"]["spend"],replay=replay,prefixes=d["prefixes"])
    for phase,start,end in (("first",1,1),("later",2,49),("early",2,17),("middle",18,33),("late",34,49)):
        bounds = total(d["bounds"][start-1:end])
        n = bounds["obligations"]
        section = report[phase] = dict(bounds=bounds, scores={}, schedules={},costs={},changes=[])
        for mode in modes:
            selected = [r for r in nodes if r["mode"]==mode and start<=r["edition"]<=end]
            totals = {s:total(r["cost"] for r in selected if r["schedule"]==s) for s in schedules}
            assert all(t["holds"]+t["verified"]==n for t in totals.values())
            section["schedules"][mode] = {s:t["verified"] for s,t in totals.items()}
            section["scores"][mode] = sum(section["schedules"][mode].values())/(2*n)
            section["costs"][mode] = total(totals.values())
            if mode==leader:
                section["removal_cost"] = total(r["removal_cost"] for r in selected)
                for r in selected:
                    a,b = r["result"],r["removal"]
                    change = a["stats"].get("verified",0)-b["stats"].get("verified",0)
                    if a["report"]["queries"] != b["report"]["queries"]:
                        section["changes"].append([r["edition"],r["schedule"],change,
                                                   a["digest"]!=b["digest"]])
                    else:
                        assert change==0 and a["digest"]==b["digest"]
    return report


def compare(businesses, phase, competitor, leader):
    effects = [b[phase]["scores"][leader]-b[phase]["scores"][competitor] for b in businesses]
    worst = min((b[phase]["schedules"][leader][s]-v)/b[phase]["bounds"]["obligations"]
                for b in businesses for s,v in b[phase]["schedules"][competitor].items())
    return dict(effects=effects,mean=statistics.mean(effects),worst_schedule=worst,
                sd=statistics.stdev(effects),
                omit_one=[statistics.mean(c) for c in itertools.combinations(effects,len(effects)-1)])


if __name__=="__main__":
    directory,output,revision,expected=sys.argv[1:]
    assert int(expected) in (4, 8)
    shared = None
    businesses = []
    for i in range(int(expected)):
        report = json.loads((Path(directory)/f"business-{i}.json").read_bytes())
        assert report["revision"]==revision and report["number"]==i and "current" not in report
        identity = [report["files"],report["modes"],report["paired"]["samples"],
                    report["paired"]["rules"],report["training"]["episodes"],report["training"]["traces"]]
        if report.get("extra"):
            identity.extend([report["extra"]["rules"],report["extra"]["samples"]])
        assert shared is None or shared==identity
        shared=identity
        businesses.append(summarize(report))
    leader = "routes" if report.get("extra") else "pairs"
    paired = {phase:{m:compare(businesses,phase,m,leader) for m in report["modes"] if m!=leader}
              for phase in ("first","later","early","middle","late")}
    for phase in ("first","later"):
        print(phase, {m:r["mean"] for m,r in paired[phase].items()})
    Path(output).write_text(json.dumps(dict(revision=revision, businesses=businesses, paired=paired),
                                      indent=2,sort_keys=True,allow_nan=False))
