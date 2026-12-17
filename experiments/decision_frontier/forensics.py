"""Retrospective oracle. No solver imports and no writes to a recipient."""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from judge import audit, due, expected
from reference import _positive
from replay import _read, validate
from reporting_engine.ports import digest, wire

TARGETS = ("6b29a50abc02cd68b183b4bcc3359a7ed138a2fa", "a5a8bcfa488feebc01c2b47a15223180fbf3ab34")


def exact(rows):
    return {k for k in rows[0][1] if all(r[k] == rows[0][1][k] for _, r in rows)}


def feasible(rows, offers):
    # A scenario is the observable reply vector, never a probability distribution.
    groups = defaultdict(list)
    for w, r in rows:
        domains = []
        for o in offers:
            bit = "yes" if _positive(w, o["test"]) else "no"
            domains.append((bit, "unknown") if o.get("uncertain") else (bit,))
        for v in product(*domains):
            groups[v].append((w, r))
    return groups


def trees(groups, offers, at=0, left=2, used=()):
    """All adaptive trees, including non-separating and uncertain reads."""
    facts = exact([row for g in groups.values() for row in g])
    leaf = (frozenset(k for k in facts if k.startswith("prior")), frozenset(
        k for k in facts if not k.startswith("prior")), 2-left, used)
    yield {v:leaf for v in groups}
    for i,o in enumerate(offers):
        end = at + o["delay"]
        if (o["id"] in used or o["cost"]>left or o["purpose"]!="report"
                or end>=o["until"] or end>2):
            continue
        branches = [trees({v:g for v,g in groups.items() if v[i]==a},offers,end,left-o["cost"],
                          used+(o["id"],)) for a in sorted({v[i] for v in groups})]
        for paths in product(*branches):
            yield {v:outcome for path in paths for v,outcome in path.items()}


def utility(leaf):
    priors,other,cost,reads=leaf
    return len(priors),len(other),-cost,-len(reads)


def original(rows,offers):
    from reference import _options
    args=dict(horizon=30,due=3,decision_due=2)
    plans={}
    groups=feasible(rows,offers)

    def step(pool,choices,at,left,path):
        scores=_options(args,pool,choices,at,left)
        pick=max(scores,key=scores.get)
        if pick is None:
            return path
        o,=[m for m in choices if m["id"]==pick]
        reply=vector[offers.index(o)]
        selected=[(w,r) for w,r in pool if reply=="unknown" or _positive(w,o["test"])==(reply=="yes")]
        return step(selected,[m for m in choices if m!=o],at+o["delay"],left-o["cost"],path+(pick,))

    for vector in groups:
        plans[vector]=step(rows,sorted(offers,key=lambda o:o["id"]),0,2,())
    return plans


def diagnose(rows,offers,vault,receipt,moves):
    decision={k for k in receipt if k.startswith("prior") and len(receipt[k])==1}
    unresolved={k for k in receipt if k.startswith("prior")}-decision
    if not unresolved:
        return Counter(),{}
    groups=feasible(rows,offers)
    vector=tuple(vault[o["id"]] for o in offers)
    assert vector in groups
    paths=original(rows,offers)
    pool=list(trees(groups,offers))
    base=next(t for t in pool if all(t[v][3]==p for v,p in paths.items()))
    assert base[vector][0]==decision and base[vector][3]==tuple(m[1]["ask"] for m in moves[:-1])
    floor=min(map(utility,base.values()))
    best=max(pool,key=lambda t:utility(t[vector]))
    optimum=len(best[vector][0])
    gain=optimum-len(decision)
    # Classify the 175 per key using the synthetic answers, without treating them as receipts.
    all_read=exact([(w,r) for w,r in rows if all(
        o["purpose"]!="report" or vault[o["id"]]=="unknown" or
        _positive(w,o["test"])==(vault[o["id"]]=="yes") for o in offers)])
    potential=set().union(*(p[vector][0] for p in pool))
    c=Counter(open=len(unresolved),net=gain,exclusive=len(potential)-optimum,
              timing=len(unresolved & (all_read-potential)),blind=len(unresolved-all_read))
    if not gain:
        return c,{}
    equal=[p for p in pool if min(map(utility,p.values()))>=floor]
    counts=[p for p in pool if min(map(utility,p.values()))[:2]>=floor[:2]]
    secure=[p for p in pool if all(base[v][0]<=p[v][0] and base[v][1]<=p[v][1] for v in groups)]
    same=[p for p in secure if all(p[v][2]<=base[v][2] for v in groups)]
    for key,options in (("root",equal),("counts",counts),("protected",secure),("noExtra",same)):
        c[key]=max(len(t[vector][0]) for t in options)-len(decision)
    winner=max(pool,key=lambda t:(utility(t[vector])[0],min(map(utility,t.values())),
                                   len(decision&t[vector][0]),utility(t[vector])))
    alt=winner[vector]
    protected=max(secure,key=lambda p:utility(p[vector]))
    c["episodes"]=1
    c["extraCost"]+=protected[vector][2]-base[vector][2]
    # One concrete witness for why the oracle path may not dominate in advance.
    dangers=[(v,sorted(base[v][0]-winner[v][0]),sorted(base[v][1]-winner[v][1]))
             for v in groups if base[v][0]-winner[v][0] or base[v][1]-winner[v][1]]
    return c,dict(baseline=base[vector][3],path=alt[3],answers=dict(zip(alt[3],(
        vault[q] for q in alt[3]),strict=True)),floor=floor,alternative=min(map(utility,winner.values())),
        gained=sorted(alt[0]-decision),lost=sorted(decision-alt[0]),protected=protected[vector][3],
        counterexample=dangers[:1],labels=[o["id"] for o in offers],counts=c)


def ledgers(path,wave):
    draw,packets=_read(Path(path))
    assert draw[:2]==[TARGETS[wave-1],str(wave)]
    cells=defaultdict(dict)
    for (job,arm),group in packets.items():
        ledger=validate(group)
        m,s,c=re.fullmatch(r"compare \((\w+) (\w+) (\w+)\)",job).groups()
        assert ledger["seed"]==int(digest([draw[2],m,s])[:16],16) and ledger["wave"]==wave
        assert (m,s,c)==tuple(ledger[k] for k in ("medium","start","condition"))
        cells[m,s,c][arm]=ledger,audit(ledger)
    assert len(cells)==16
    for cell,arms in sorted(cells.items()):
        assert set(arms)=={"enginekeep","enginereset","rivalkeep","rivalreset"}
        assert len({v["sources"] for _,v in arms.values()})==1
        for task,*_ in due():
            observations=[(h["history"][task][-1]["body"]["claims"],
                           [m[1].get("ask") for m in h["history"][task][0]]) for h,_ in arms.values()]
            assert len(set(map(wire,observations)))==1
        yield cell,arms["enginekeep"][0]


def investigate(path,wave):
    counts=Counter()
    for cell,ledger in ledgers(path,wave):
        for task,party,period,rev in due():
            moves,_,_,seen=ledger["history"][task]
            rows,offers,vault=expected(ledger,party,period,rev)
            c,entry=diagnose(rows,offers,vault,seen["body"]["claims"],moves)
            counts.update(c)
            if entry:
                print("CASE",wave,"/".join(cell),task,wire(entry).decode())
    print("DIAGNOSIS",wave,wire(counts).decode())
    assert (counts["open"],counts["net"])==[(56,17),(119,11)][wave-1]


if __name__=="__main__":
    for n,path in enumerate(sys.argv[1:],1):
        investigate(path,n)
