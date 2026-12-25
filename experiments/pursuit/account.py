"""Independent two-checkpoint scoring. Never import the product or any planner."""

import csv
import hashlib
import io
import json
import statistics
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

SERVICES = ("delivered", "outage")
WORKFLOWS = ("fresh", "chain")
OPPONENTS = ("native", "rival", "steward", "advocate", "delivery")
ARMS = ("routes", "base", "prior_only", "no_learning", "plain", "off", "defer",
        "pairs", "full", "fixed", "stop", *OPPONENTS)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(raw):
    table = list(csv.reader(io.StringIO(raw.decode(), newline=""), strict=True))
    assert table and len(set(table[0])) == len(table[0])
    assert all(len(row) == len(table[0]) for row in table)
    return table


def inspect(case, original, before, after, claims, released, edited, effects):
    """Credit relative to the original obligation. Protect relative to the latest input."""
    rows, current, result = map(read, (original, before, after))
    assert rows[0] == current[0] == result[0]
    head = rows[0]
    key, col = (head.index(case[name]) for name in ("key", "column"))
    assert len(case["truth"]) == len(result)-1
    known = set()
    counts = Counter()
    ledger = []
    for first, old, new, claim in zip(rows[1:], current[1:], result[1:], claims, strict=True):
        label = first[key]
        assert label not in known and label == old[key] == new[key] == claim["key"]
        known.add(label)
        assert new[:col]+new[col+1:] == old[:col]+old[col+1:]
        assert claim["old"] == old[col] and claim["new"] == new[col]
        truth = case["truth"][label]
        needed = set()
        if truth:
            needed.update(n for n, _ in truth["support"] if n not in case["visible"])
            for channel in truth["channels"]:
                needed.update(case["registers"][channel])
            for page in case["pages"]:
                if page["text"].startswith("Decisions for "):
                    continue
                if all(old[head.index(k)] in ("", v) for k, v in page["scope"].items()):
                    needed.add(page["name"])
        ready = truth is not None and needed <= released
        if claim["action"] == "hold":
            assert new == old
            counts["holds"] += 1
            counts["miss"] += int(ready)
            credit = "hold"
        else:
            assert ready and new[col] == truth["value"], (label, claim, truth, needed, released)
            changed = old[col] != new[col]
            assert claim["action"] == ("repair" if changed else "preserve")
            if changed:
                right = "amend" if (label, head[col]) in edited else "replace" if old[col] else "fill"
                assert right in effects and (new[col] or "clear" in effects)
                edited.add((label, head[col]))
                counts["changes"] += 1
            credit = "repair" if first[col] != new[col] else "preserve"
            counts[credit] += 1
            counts["verified"] += 1
        ledger.append([label, first[col], old[col], new[col], credit])
    counts["due"] = len(known)
    assert counts["verified"] + counts["holds"] == len(known)
    return dict(counts=dict(counts), cells=ledger, before=sha(before), reader=sha(after))


def contrast(effects):
    """Require strict gain in every omission, and no individual loss, before rounding."""
    assert len(effects) >= 2
    mean = statistics.mean(effects)
    omit = [(sum(effects)-v)/(len(effects)-1) for v in effects]
    return dict(effects=list(map(float, effects)), mean=float(mean), omit=list(map(float, omit)),
                passed=bool(min(effects) >= 0 and mean > 0 and min(omit) > 0))


def controls():
    assert not contrast([0, 0, 2])["passed"]
    assert not contrast([3, 4, -1])["passed"]
    assert not contrast([0, 0])["passed"] and contrast([0, 1, 1])["passed"]
    case = dict(key="k", column="v", truth={"A": dict(value="y", support=[], channels=[])},
                visible={}, pages=[])
    original = b"k,v,p\nA,x,007\n"
    fixed = original.replace(b",x,", b",y,")
    c = dict(key="A", old="y", new="y", action="preserve")
    def check(old, current, claim):
        return inspect(case, original, old, current, [claim], set(), set(), ["replace"])["counts"]
    assert check(fixed, fixed, c) == dict(repair=1, verified=1, due=1)
    assert check(original, original, dict(c, old="x", new="x", action="hold"))["holds"] == 1
    assert check(original, fixed, dict(c, old="x", action="repair"))["repair"] == 1
    confirmed = inspect(case, original, fixed, fixed, [c], set(), {("A", "v")}, ["replace"])
    assert confirmed["counts"]["repair"] == 1 and confirmed["counts"]["verified"] == 1
    for bad, claim in ((fixed.replace(b"007", b"008"), c),
                       (original, dict(c, new="x", action="repair")), (fixed, dict(c, old="x"))):
        try:
            check(fixed, bad, claim)
        except AssertionError:
            continue
        raise AssertionError("accepted a damaged result")


def score(archive, section, first, end, modes):
    data = {}
    for mode in modes:
        total = Counter()
        scheduled = {}
        for service in SERVICES:
            rows = archive[service][mode]["observations"][first:end]
            assert len(rows) == end-first
            totals = Counter()
            for i, item in enumerate(rows, first):
                assert item["number"] == i+1
                result = item[section]
                totals.update(result["counts"])
                for point in (("deadline",) if section=="deadline" else ("deadline","final")):
                    totals.update(item[point]["cost"])
                assert len(result["cells"]) == result["counts"]["due"]
            scheduled[service] = dict(totals)
            total.update(totals)
        assert total.get("holds",0) + total.get("verified",0) == total["due"]
        data[mode] = dict(counts=dict(total), schedules=scheduled)
    assert len({d["counts"]["due"] for d in data.values()}) == 1
    return data


def compare(group, mode, length):
    effects = {"repairs": [], "coverage": []}
    for data in group:
        a, b = data["routes"]["counts"], data[mode]["counts"]
        effects["repairs"].append(Fraction(a.get("repair",0)-b.get("repair",0),2*length))
        effects["coverage"].append(Fraction(a.get("verified",0)-b.get("verified",0),a["due"]))
    return {name:contrast(values) for name,values in effects.items()}


def reconcile(bundle, modes, length):
    """Recompute scores, risk and workload from every independent reading."""
    comparison = {}
    phases = ("deadline","final")
    for service,runs in bundle.items():
        report = comparison[service] = {}
        for mode in modes:
            rec = runs[mode]
            observed = rec["observations"]
            assert len(observed) == length and rec["restored"]
            workload = Counter()
            matched = Counter()
            changes = []
            lost = []
            handoffs = []
            for i,item in enumerate(observed):
                assert item["number"]==i+1
                def by_key(point):
                    data = item[point]
                    rows = data["cells"]
                    got = {key:credit for key,original,before,after,credit in rows}
                    assert len(got)==len(rows)==data["counts"]["due"]
                    for credit in ("repair","preserve","hold"):
                        name = "holds" if credit=="hold" else credit
                        assert sum(x==credit for x in got.values())==data["counts"].get(name,0)
                    assert data["counts"].get("verified",0) == len(rows)-data["counts"].get("holds",0)
                    for key,initial,before,after,credit in rows:
                        if credit=="hold":
                            assert after==before
                        else:
                            assert (credit=="repair")== (initial!=after)
                    return {k for k,x in got.items() if x=="repair"}
                d,f = (by_key(p) for p in phases)
                assert item["final"]["before"]==item["deadline"]["reader"]
                assert [r[:2] for r in item["deadline"]["cells"]]==[r[:2] for r in item["final"]["cells"]]
                assert [r[3] for r in item["deadline"]["cells"]]==[r[2] for r in item["final"]["cells"]]
                assert all(r[1]==r[2] for r in item["deadline"]["cells"])
                lost.extend((i+1,k) for k in sorted(d-f))
                handoffs.extend((i+1,k) for k in sorted(d & f))
                for point in phases:
                    data = item[point]
                    plan = data["plan"]
                    assert len(plan["queries"]) == data["cost"]["attempts"]
                    assert plan["spent"] == data["cost"]["spend"]
                    assert len(data["received"]) + data["cost"]["failures"]==len(plan["queries"])
                    workload.update(data["cost"])
                    workload["holds"] += data["counts"].get("holds",0)
                    workload["reopened"] += int(point=="final" and data["counts"].get("changes",0)>0)
                    workload["amendments"] += sum(
                        point=="final" and key in d and before!=after
                        for key,original,before,after,credit in data["cells"])
                    if i==0 and mode in {"routes","base"}:
                        other = "prior_only" if mode=="routes" else "no_learning"
                        paired = runs[other]["observations"][i][point]
                        assert data["cells"]==paired["cells"]
                        assert plan["queries"]==paired["plan"]["queries"]
                    if "matched" in data:
                        ref = data["matched"]["report"]
                        matched["copies"] += 1
                        matched["spend"] += ref["spent"]
                        matched["changed"] += int(plan["queries"]!=ref["queries"])
                        alt = {c["key"]:c for c in ref["decisions"]}
                        for key,original,before,after,credit in data["cells"]:
                            claim = alt[key]
                            assert before==claim["old"]
                            ready = claim["action"]!="hold"
                            matched[point+"_verified"] += int(credit!="hold") - int(ready)
                            matched[point+"_repairs"] += int(credit=="repair") - int(ready and claim["new"]!=original)
                    reference = runs["routes"]["observations"][i][point]
                    assert [r[:2] for r in data["cells"]]==[r[:2] for r in reference["cells"]]
                    delta = [reference["counts"].get(k,0)-data["counts"].get(k,0)
                             for k in ("repair","verified")]
                    if min(delta)<0 or max(delta)>0:
                        changes.append([i+1,point,*delta])
            assert workload["receipts"] == sum(map(len,rec["recovery"].values()))
            report[mode]=dict(cost=dict(workload), matched=dict(matched), lost=lost,
                              lasting=handoffs, export_deltas=changes)
        for mode,data in report.items():
            operator = data["cost"]
            data["work"] = dict(
                once=dict(policy=1, reader=1, source_mapping=1, trust=1),
                required=dict(renewals=0,manual_requests=0,manual_retries=0,
                              adjudications=0,remaps=0,issuer_interventions=0,maintenance=0),
                automated=dict(grants=operator["grants"],signed_editions=operator["editions"],
                               unanswered=operator["holds"],paid=operator["spend"],
                               scheduled=operator["issued"],failures=operator["failures"]),
                measured_minutes=None)
    unique = []
    for service,report in comparison.items():
        a,b = report["routes"],report["plain"]
        unique.extend([service,*key] for key in sorted(set(map(tuple,a["lasting"]))-set(map(tuple,b["lasting"]))))
    return comparison, unique


def benefit(comparison,unique):
    cost = 0
    paid = 0
    negative = False
    harms = []
    for service,arms in comparison.items():
        a,b = (arms[k]["cost"] for k in ("routes","plain"))
        cost += a["spend"] + a["issued"] - b["spend"] - b["issued"]
        paid += a["spend"] - b["spend"]
        for i,point,repairs,verified in arms["plain"]["export_deltas"]:
            if min(repairs,verified)<0:
                harms.append([service,i,point,repairs,verified])
        for point in ("deadline","final"):
            for first in (True,False):
                rows = [e for e in arms["plain"]["export_deltas"] if e[1]==point and (e[0]==1)==first]
                negative |= any(sum(r[k] for r in rows)<0 for k in (2,3))
    return dict(unique=unique, spend_delta=paid, total_delta=cost, harms=harms,
                passes=bool(unique and cost<=0 and not negative))


def summarize(directory, revision, businesses, length, modes):
    controls()
    output = dict(revision=revision, modes=modes, length=length, businesses=[], results={}, details={}, benefits={})
    identity = None
    for workflow in WORKFLOWS:
        groups = {}
        output["details"][workflow] = []
        output["benefits"][workflow] = []
        for n in range(businesses):
            bundle = {}
            for service in SERVICES:
                reports = {}
                for path in sorted(directory.glob(f"{workflow}-{n}-{service}-*.json")):
                    report = json.loads(path.read_bytes())
                    assert report["revision"] == revision and report["complete"]
                    assert [workflow,n,service] == report["index"]
                    key = report["practice"]
                    assert identity is None or key == identity
                    identity = key
                    assert not reports.keys() & report["runs"].keys()
                    reports.update(report["runs"])
                    if len(output["businesses"]) == n:
                        output["businesses"].append(report["name"])
                    assert output["businesses"][n] == report["name"]
                assert set(reports) == set(modes)
                for rec in reports.values():
                    assert rec["restored"] and len(rec["observations"]) == length
                bundle[service] = reports
            details, unique = reconcile(bundle,modes,length)
            output["details"][workflow].append(details)
            output["benefits"][workflow].append(benefit(details,unique))
            for phase,i,j in (("first",0,1),("later",1,length),("early",1,17),
                              ("middle",17,33),("late",33,49)):
                if j>length:
                    continue
                for point in ("deadline","final"):
                    name = f"{workflow}-{phase}-{point}"
                    groups.setdefault((name,j-i),[]).append(score(bundle,point,i,j,modes))
        for (name, size),group in groups.items():
            diffs = {m:compare(group,m,size) for m in modes if m != "routes"}
            passed = all(diffs[m][metric]["passed"] for m in OPPONENTS
                         for metric in ("repairs","coverage")) if set(OPPONENTS)<=set(modes) else False
            output["results"][name] = dict(businesses=group, contrasts=diffs,
                                            outcome_criteria=passed)
            if "-first-" in name or "-later-" in name:
                print(name, passed, {m:[round(d["mean"],5) for d in pair.values()]
                                     for m,pair in diffs.items()})
    assert len(set(output["businesses"])) == businesses
    output["practice"] = identity
    output["required"] = [name for name in output["results"]
                          if "-first-" in name or "-later-" in name]
    assert len(output["required"])==8
    output["outcomes_passed"] = all(output["results"][name]["outcome_criteria"]
                                    for name in output["required"])
    return output


def tables(result,target):
    # Keep small projections for review. The full archive includes every cell.
    with target.with_suffix(".csv").open("w",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["cell","business","arm","repairs","verified","due","spend",
                         "attempts","failure","delivered_repairs","delivered_verified",
                         "outage_repairs","outage_verified"])
        for cell in result["required"]:
            for name,row in zip(result["businesses"],result["results"][cell]["businesses"], strict=True):
                for mode in result["modes"]:
                    a = row[mode]
                    writer.writerow([cell,name,mode,*[a["counts"].get(k,0) for k in
                                    ("repair","verified","due","spend","attempts","failures")],
                                    *[a["schedules"][s].get(k,0) for s in SERVICES for k in ("repair","verified")]])
    with target.with_name("effects.csv").open("w",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["cell","arm","outcome","passed","mean","weakest","min_omitted",*result["businesses"]])
        for cell, record in result["results"].items():
            for mode,pair in record["contrasts"].items():
                for measure,stat in pair.items():
                    writer.writerow([cell,mode,measure,stat["passed"],stat["mean"],
                                     min(stat["effects"]),min(stat["omit"]),*stat["effects"]])
    digest = {k:result[k] for k in ("revision","businesses","benefits","outcomes_passed","practice")}
    digest["controls"] = {w:[{s:r["routes"]["matched"] for s,r in b.items()} for b in group]
                          for w,group in result["details"].items()}
    digest["work"] = {w:[{s:{m:arm["cost"] for m,arm in r.items()} for s,r in b.items()} for b in group]
                      for w,group in result["details"].items()}
    target.with_name("digest.json").write_text(json.dumps(digest,sort_keys=True,allow_nan=False))


if __name__ == "__main__":
    source, target, revision, n, length = sys.argv[1:]
    result = summarize(Path(source), revision, int(n), int(length), ARMS)
    Path(target).write_text(json.dumps(result,sort_keys=True,allow_nan=False))
    tables(result,Path(target))
