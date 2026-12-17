"""Independent per-edition oracle without imports from the publisher or either contender."""

from collections import Counter
from copy import deepcopy


def reference(low, high, pool, names, rev):
    a,b = names
    left = low + (2 if rev >= 4 else 0)
    right = high + (3 if rev == 8 else 0)
    uncertain = rev in (2,6)
    if rev == 1:
        left += pool
    elif not uncertain:
        right += pool
    radius = pool if uncertain else 0
    condition = "uncertain" if uncertain else ("unchanged" if rev == 1 else "changed")
    return {"total":left+right+radius,"bounds":{a:[left,left+radius],b:[right,right+radius]},
            "exact":{} if uncertain else {a:left,b:right},
            "impact":{"continuity":"unchanged","review":condition,"allocation":condition}}


def expected_keys(count):
    return {(n,k) for n in range(1,count+1) for k in ("archive","decision","dashboard")
            if n!=4 or k!="dashboard"}


def grade(history, count, case):
    keys = Counter((d["revision"],d["reader"]) for d in history)
    assert keys == Counter(expected_keys(count)), ("membership",keys)
    late = 0
    for entry in history:
        n = entry["revision"]
        assert entry["payload"] == reference(*case,n), "content"
        release = 10*(n-1)+1
        assert entry["received"] >= release and entry["observed"]>=entry["received"],"causality"
        if n==4:
            assert 41 <= entry["received"] <= entry["observed"] <= 49, "recovery"
            late += 1
        else:
            assert entry["observed"]<=release+8, ("late",entry)
        if n==6:
            assert entry["received"]>=53, "independent hold"
    return late


def mutations():
    case = (54,36,10,["A","B"])
    rows = [{"revision":n,"reader":k,"received":1,"observed":2,"payload":reference(*case,1)}
            for n,k in expected_keys(1)]
    grade(rows,1,case)
    for reason,mutate in [
        ("membership",lambda d:d.pop()),
        ("membership",lambda d:d.append(d[0])),
        ("membership",lambda d:d.clear()),
        ("content",lambda d:d[0]["payload"]["exact"].update(A=36,B=64)),
        ("content",lambda d:d[1]["payload"]["impact"].update(review="changed")),
        ("content",lambda d:d[0]["payload"].update(total=99)),
        ("content",lambda d:d.insert(0,d.pop(0)) or d[0].update(payload=reference(*case,3))),
        ("late",lambda d:d[0].update(observed=10)),
        ("causality",lambda d:d[0].update(observed=0)),
    ]:
        changed = deepcopy(rows)
        mutate(changed)
        try:
            grade(changed,1,case)
        except AssertionError as exc:
            assert reason in str(exc),str(exc)
        else:
            raise AssertionError(reason)
    print("JUDGE missing skipped duplicate swapped impact amount stale late causality")
