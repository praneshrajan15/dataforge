"""Independent reference using decimal quantities and full receiver history."""

from collections import Counter
from copy import deepcopy
from decimal import ROUND_HALF_UP, Decimal


def demand(condition, reason):
    if not condition:
        raise AssertionError(reason)


def reference(case, revision):
    result = {}
    for position, row in enumerate(case["rows"]):
        units = sum(Decimal(n)/case["unit"] for n in row["parts"])
        if revision == 2 and position == 1:
            units += 3
        amount = int(units.quantize(Decimal(1), rounding=ROUND_HALF_UP))
        if case["day"] >= "2025-07-01":
            amount -= row["fee"]
        if row["used"] == 0:
            amount += row["credit"]
        result[row["key"]] = amount + row["manual"]
    demand(result["bay"] == case["issued"]["bay"], "reference protection")
    return result


def oracle(series, readers, minute):
    all_due, completed = {}, {}
    for i,case in enumerate(series):
        scheduled = 10*i+1
        if minute < scheduled:
            continue
        for revision in (1,2):
            release = scheduled + (revision-1)*5
            if revision == 2 and (i >= 3 or minute < release):
                continue
            state = "verified"
            accepted = release
            if i == 3:
                accepted = 41
            if i == 5:
                accepted = 54
                if minute < 54:
                    state = "withheld"
            if i == 7:
                accepted = 74
                if minute < 74:
                    state = "hold"
            if i in (6,8):
                state = "hold"
            for reader in readers:
                key = case["day"], revision, reader
                all_due[key] = release+5, state
                if state == "verified":
                    completed[key] = accepted, reference(case,revision)
    return all_due, completed


def grade(data, expected, readers):
    due, correct = expected
    demand(due and len(data["obligations"]) == len(due), "membership")
    demand(data["grants"] == 1, "grant count")
    for d,v,k,deadline,state,fact in data["obligations"]:
        demand(due.get((d,v,k)) == (deadline,state), ("outcome",d,v,k,state,fact))
        if state != "verified":
            demand(fact, "missing fact")
    demand(len({tuple(r[:3]) for r in data["obligations"]}) == len(due), "unique membership")
    history = data["history"]
    demand(Counter(tuple(r[:3]) for r in history) == Counter(correct.keys()),"receipt membership")
    demand(Counter(tuple(r[:5]) for r in history) ==
           Counter(tuple(r) for r in data["accepted"]), "audit completeness")
    editions = {}
    for d,v,k,t,seal,rows in history:
        demand(correct[d,v,k] == (t,rows), "reader values or time")
        demand(editions.setdefault((d,v),seal) == seal,"mixed editions")
    late = [r for r in history if r[3] > due[tuple(r[:3])][0]]
    for delivery in late:
        earlier = history[:history.index(delivery)]
        demand(any(d > delivery[0] and k == delivery[2] for d,v,k,*_ in earlier),
               "newer head must precede archive recovery")
    observations = data["observed"]
    demand(Counter(tuple(r[:3]) for r in observations) == Counter(correct.keys()),"read coverage")
    for d,v,k,t,seal,rows in observations:
        demand(correct[d,v,k] == (t,rows) and editions[d,v] == seal,"stale observation")
    head = max(editions)
    demand(len(data["dashboard"]) == len(readers) and
           {r[2] for r in data["dashboard"]} == set(readers),"dashboard population")
    for d,v,k,_,seal,rows in data["dashboard"]:
        demand((d,v) == head and seal == editions[head] and rows == correct[d,v,k][1],
               "dashboard regression")
    effects = [(d,v) for d,v,t,event in data["attempts"] if event=="commit"]
    demand(Counter(effects) == Counter(editions.keys()), "duplicate execution")
    return len(correct)


def challenge():
    """Test the judge before opening any unseen materials."""
    key = ("2025-01-01",1,"csv")
    rows = {"a":1,"b":3}
    expected = ({key:(6,"verified")},{key:(1,rows)})
    record = [*key,1,"abc",dict(reversed(list(rows.items())))]
    good = {"grants": 1,"obligations": [[*key,6,"verified",""]],"history": [record],
                "dashboard": [list(record)],"accepted": [record[:5]],"observed": [list(record)],
                "attempts": [[key[0],1,1,"commit"]]}
    grade(good,expected,["csv"])
    changes = [
        ("membership",lambda x:x["obligations"].clear()),
        ("read coverage",lambda x:x["observed"].clear()),
        ("reader values or time",lambda x:x["history"][0].__setitem__(5,{"a":3,"b":1})),
        ("reader values or time",lambda x:x["history"][0].__setitem__(5,{"a":1,"b":3,"c":4})),
        ("dashboard regression",lambda x:x["dashboard"][0].__setitem__(4,"stale")),
        ("receipt membership",lambda x:x["history"].insert(0,[*key,0,"earlier",{"a":2}])),
        ("duplicate execution",lambda x:x["attempts"].append(x["attempts"][0])),
        ("audit completeness",lambda x:x["accepted"].clear()),
        ("stale observation",lambda x:x["observed"][0].__setitem__(4,"wrong")),
    ]
    for reason,damage in changes:
        bad = deepcopy(good)
        damage(bad)
        try:
            grade(bad,expected,["csv"])
        except AssertionError as exc:
            demand(str(exc) == reason, "wrong rejection")
        else:
            raise AssertionError("failed mutation "+reason)
    print("JUDGE", [label for label,_ in changes], flush=True)
