"""Validate the complete synthetic calendar before any enrolled decision is scored."""

import copy
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cohort_a
import cohort_b
from review_answers import check


def calendar():
    groups = (cohort_a.businesses(),cohort_b.businesses())
    assert [len(group) for group in groups]==[4,4]
    families = [*groups[0],*groups[1]]
    assert len({f["name"] for f in families})==8
    assert len({f["editions"][0]["csv"] for f in families})==8
    for family in families:
        cases,later = family["editions"],family["late"]
        assert len(cases)==len(later)==49
        assert len({c["csv"] for c in cases+later})==1
        assert len({json.dumps(c["truth"],sort_keys=True) for c in cases})>=2
        amendments = 0
        for first,last in zip(cases,later,strict=True):
            assert all(first[k]==last[k] for k in ("column","day","key","budget","queries"))
            for case in (first,last):
                check(case)
                targets = [k for k,v in case["truth"].items() if v]
                assert targets and 3<=len(case["pages"])<=6
                assert sum(not p["firm"] for p in case["pages"])==1
                assert 2<=case["budget"]<=5 and 2<=case["queries"]<=5
                assert all(1<=p["cost"]<=3 for p in case["pages"])
                # At least one damaged key must independently fail for every edition.
                damaged = copy.deepcopy(case)
                damaged["truth"][targets[0]]["value"] += "X"
                try:
                    check(damaged)
                except AssertionError:
                    pass
                else:
                    raise AssertionError("changed key accepted")
            amendments += sum(v is not None and last["truth"][k] is not None and
                              v["value"] != last["truth"][k]["value"] for k,v in first["truth"].items())
        assert amendments>0
        print("checked",family["name"],len(cases),amendments)
    return families


if __name__=="__main__":
    raw=json.dumps(calendar(),sort_keys=True,separators=(",",":")).encode()
    print(hashlib.sha256(raw).hexdigest())
    Path(sys.argv[1]).write_bytes(raw)
