"""Run the unchanged v2 scheduled projection against three additional signed semantics."""
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outcome_assurance"))
from native import rebuild  # noqa: E402
from publisher import DICTIONARIES  # noqa: E402

from dataforge.reports.assurance.analysis import assess  # noqa: E402
from dataforge.reports.assurance.protocol import sha  # noqa: E402


def reproduce(db):
    db.execute("CREATE TEMP TABLE versions(seq int,effective date,known int,item text,"
               "amount int,credit int,flag int,analyst int,targets text[],PRIMARY KEY(seq,item))")
    policy = dict(successors=["a","b"], dictionaries=DICTIONARIES, formats=["csv"],
                  definition="allocate", parent="old", effective="2025-07-01",
                  prior_hash=sha([]), prior="issued")
    cases = [
        ([60,40],["ab","ab"],"xy",{}, [[100,100],[100,100]], [[0,100],[0,100]]),
        ([54,36,10],["a","b","ab"],"z",{"a":[60,100]},[[54,64],[36,46]],[[64,64],[36,36]]),
        ([54,36,10],["a","ab","b"],"z",{},[[90,90],[10,10]],[[54,90],[10,46]]),
        ([54,36,10],["a","ba","b"],"z",{},[[54,54],[46,46]],[[54,90],[10,46]])]
    for rev,(values,options,group,bounds,old,correct) in enumerate(cases,1):
        rows = [[k,n,0,0,0] for k,n in zip("xyz",values)]
        routes = {r[0]:list(v) for r,v in zip(rows,options,strict=True)}
        csv = ",".join(DICTIONARIES[0])+"\n"+"\n".join(",".join(map(str,r)) for r in rows)
        doc = {"from":"old","as_of":policy["effective"],"at":1,"definition":"allocate",
               "rev":rev,"bounds":bounds,"prior":[],"together":list(group),"options":routes,
               "sources":{"csv":csv},"dictionary":DICTIONARIES[0]}
        observed = rebuild(db,policy,doc)
        expected,_ = assess(policy,doc,rows,routes)
        assert observed["bounds"] == dict(zip("ab",old))
        assert expected["bounds"] == dict(zip("ab",correct))
        print("REPRODUCED",rev,observed,expected)
        yield policy,doc,rows,expected


if __name__ == "__main__":
    with psycopg.connect("") as db:
        list(reproduce(db))
