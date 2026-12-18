"""Score from administrative records, register responses and signed reader timelines."""
from collections import Counter
from copy import deepcopy
from itertools import product

from cryptography.exceptions import InvalidSignature

from dataforge.reports.assurance.protocol import authentic, sha, verify_history


def evaluate(history,rev,answers):
    _,raw,rules,_,sources,secret,trace,_,_ = history.events[rev-1]
    names = history.issuer.names
    assert all(secret[k]==v for k,v in answers.items())
    unknown = sorted(sources.keys()-answers.keys())
    outcomes = []
    for choice in product((0,1), repeat=len(unknown)):
        actual = answers | dict(zip(unknown,choice,strict=True))
        sums = dict.fromkeys(names,0)
        for key,units in raw.items():
            route = rules[key]
            while type(route) is list:
                route = route[actual[route[0]]+1]
            sums[route] += units
        outcomes.append(sums)
    real = {name:sum(raw[k] for k in trace if trace[k]==name) for name in names}
    assert real in outcomes
    ranges = {}
    for name in names:
        values = sorted(x[name] for x in outcomes)
        ranges[name] = [values[0],values[-1]]
    impacts = {}
    for d in history.prior:
        possible = {x[d["entity"]] >= d["threshold"] for x in outcomes}
        impacts[d["id"]] = ("uncertain" if len(possible)>1 else
                            "unchanged" if d["outcome"] in possible else "changed")
    return {"total":sum(raw.values()),"bounds":ranges,"impact":impacts,
            "exact":{k:real[k] for k in names if ranges[k][0]==ranges[k][1]}}


def grade(grant,receipts,expectations):
    counts = Counter()
    verify_history(grant,[(r,o) for r,o,_ in receipts])
    keys = set()
    for ticket,observation,payload in receipts:
        r = authentic(ticket,grant["receiver"])
        w = authentic(observation,grant["witness"])
        rev,name = r["revision"],r["reader"]
        key = rev,name
        assert key not in keys and key in expectations
        keys.add(key)
        source,expected,at,deadlines = expectations[key]
        assert r["source"]==source and sha(payload)==r["value"] and payload==expected
        assert r["at"]>=at and w["at"]>=r["at"]
        counts["observed"] += 1
        counts["on_time" if w["at"]<=at+grant["sla"] else "late"] += 1
        if name=="decision":
            for d,v in expected["impact"].items():
                counts[v] += 1
                counts["exact_decision_on_time"] += int(v!="uncertain" and w["at"]<=deadlines[d])
        else:
            counts["exact_allocation_on_time"] += int(len(expected["exact"])==2
                                                       and w["at"]<=at+grant["sla"])
    assert keys==set(expectations)
    return counts


def attack(grant,receipts,expected):
    grade(grant,receipts,expected)
    first = deepcopy(receipts)
    first[0][2]["total"] += 1
    old = deepcopy(receipts)
    old[0][1]["body"]["value"] = "old"
    tests = [first,old,receipts[:-1],receipts+receipts[:1],receipts[::-1]]
    for rows in tests:
        try:
            grade(grant,rows,expected)
        except (ValueError,AssertionError,InvalidSignature) as exc:
            print("REJECTED",type(exc).__name__)
            continue
        raise AssertionError("corrupted reader history accepted")
