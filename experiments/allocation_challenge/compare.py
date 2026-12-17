"""Disclosed stress checks using an independent SQL reference and pairwise ambiguity tests."""

import sqlite3
import sys
from collections import Counter
from itertools import combinations, product

from dataforge.reports.assurance.analysis import assess
from dataforge.reports.contract import Hold

POLICY = {"successors":["east","west"],"parent":"parent","effective":"2025-07-01",
          "definition":"allocate","prior":"issued"}
OPTIONS = (["east"],["west"],["west","east"])
QUERY = """
WITH RECURSIVE history(i, bits, east, west) AS (
  VALUES(0,0,0,0)
  UNION ALL
  SELECT i+1, bits | (move << i),
         east + move * cost, west + (1-move) * cost
  FROM history JOIN choices ON position=i
)
SELECT bits, east, west FROM history
WHERE i=?
  AND (bits & ?) IN (0,?)
  AND east BETWEEN ? AND ?
  AND west BETWEEN ? AND ?
"""


def independent_db(items, permitted, grouped, restrictions):
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE choices(position int,move int,cost int)")
        for i,(key,base,credit,flag,manual) in enumerate(items):
            for unit in permitted[key]:
                db.execute("INSERT INTO choices VALUES(?,?,?)",
                           (i,int(unit=="east"),base + manual + (0 if flag else credit)))
        mask = sum(1 << i for i,row in enumerate(items) if row[0] in grouped)
        limits = [bound for unit in POLICY["successors"]
                  for bound in restrictions.get(unit,[0,10**8])]
        worlds = db.execute(QUERY,(len(items),mask,mask,*limits)).fetchall()
    db.close()
    return worlds


def check(items, options, grouped, bounds, metrics):
    permits = {row[0]:OPTIONS[n] for row,n in zip(items,options,strict=True)}
    worlds = independent_db(items,permits,grouped,bounds)
    decisions = [{"id":str(i),"entity":who,"threshold":level,
                  "edition":"issued","outcome":answer}
                 for i,(who,level,answer) in enumerate(
                     product(("east","west"),(0,1,5,9,18,99999),[False,True]))]
    event = {"as_of":"2025-07-01","from":"parent","definition":"allocate","prior":decisions,
             "bounds":bounds,"together":grouped}
    try:
        report,basis = assess(POLICY,event,items,permits)
    except Hold as exc:
        assert not worlds and "contradictory" in str(exc)
        metrics["contradictions"] += 1
        return
    assert worlds and basis["admissible"] == len(worlds)
    assert all(left+right == report["total"] for _,left,right in worlds)
    metrics["feasible"] += 1
    metrics["worlds"] += len(worlds)
    metrics["max_worlds"] = max(metrics["max_worlds"],len(worlds))
    by_name = {"east":1,"west":2}
    exact = {}
    for name,index in by_name.items():
        possible = {r[index] for r in worlds}
        assert report["bounds"][name] == [min(possible),max(possible)]
        if len(possible)==1:
            exact[name] = possible.pop()
    assert report["exact"] == exact
    for case in decisions:
        outcomes = {r[by_name[case["entity"]]] >= case["threshold"] for r in worlds}
        is_true = case["outcome"] in outcomes
        expected = "uncertain" if len(outcomes)>1 else "unchanged" if is_true else "changed"
        assert report["impact"][case["id"]]==expected
        metrics["decisions"] += 1
    if not exact:
        alternatives = basis["alternatives"]
        assert len(alternatives)==2 and alternatives[0]!=alternatives[1]
        assert all(any(a=={"east":w[1],"west":w[2]} for w in worlds) for a in alternatives)
    # Any sufficient set of identities must intersect the distinguishing bits
    # of every pair with different totals. Try every smaller questionnaire.
    separating = {u[0]^v[0] for u,v in combinations(worlds,2) if u[1]!=v[1]}
    reported = sum(1<<i for i,r in enumerate(items) if r[0] in basis["need"])
    assert reported.bit_count()==len(basis["need"]) and all(reported & d for d in separating)
    for inquiry in range(1<<len(items)):
        if inquiry.bit_count()<reported.bit_count():
            assert any((inquiry & d)==0 for d in separating)
    metrics["max_need"] = max(metrics["max_need"],reported.bit_count())


def main():
    assert not sys.flags.optimize
    inputs = [["p",2,3,0,1],["q",4,7,1,2],["r",3,1,0,0],["s",0,1,1,0]]
    metrics = Counter()
    for choices,group,bounds in product(product(range(3),repeat=4),
                                        ([],["p","s"],["q","r","s"]),
                                        ({},{"east":[5,12]},{"east":[6,6],"west":[10,10]})):
        check(inputs,choices,group,bounds,metrics)
    full = [[f"p{i}",2**i,0,0,0] for i in range(8)]
    check(full,[2]*8,[],{},metrics)
    check(full[::-1],[2]*8,["p1","p4"],{"west":[13,176]},metrics)
    check([["x",99999,99999,0,99999]], [2],[],{},metrics)
    assert metrics["feasible"]+metrics["contradictions"]==732
    assert metrics["max_worlds"]==256 and metrics["max_need"]==8
    print("ALLOCATION",metrics)


if __name__=="__main__":
    main()
