"""Counterfactual comparison on sealed histories. No authorization to fetch new records."""
from __future__ import annotations

import sys
from collections import Counter
from itertools import combinations

from forensics import due, expected, feasible, ledgers, original, trees, utility
from materials import raw
from reporting_engine.ports import wire
from reporting_engine.understanding.admission import certify
from reporting_engine.understanding.discover import solve
from rival import solve as competing


def raw_snapshot(ledger,party,month,rev):
    source,_=raw(ledger["wave"],ledger["seed"],month,ledger["condition"])
    grant=ledger["grant"]["body"]
    papers=[p for page in ledger["pages"][:rev] for p in page["body"]["instruments"]]
    return dict(source,period=month,papers=source["papers"]+papers,recipient=party,now=0,
                asof=grant["calendar"][rev-1],answers={},budget=grant["budget"],
                powers=grant["powers"],registrar=grant["registrar"],horizon=30,due=3,decision_due=2)


def oracle(rows,offers):
    legal=sorted([o for o in offers if o["purpose"]=="report" and o["delay"]<o["until"] and
                  o["cost"]<=2 and o["delay"]<=2],key=lambda o:o["id"])
    groups=feasible(rows,legal)
    paths=original(rows,legal)
    pool=list(trees(groups,legal))
    base=next(t for t in pool if all(t[v][3]==p for v,p in paths.items()))
    bounds={v:max(len(t[v][0]) for t in pool) for v in groups}
    secure=[t for t in pool if all(b[0]<=t[v][0] and b[1]<=t[v][1] for v,b in base.items())]

    def rank(t):
        return (sorted((bounds[v]-len(t[v][0]) for v in groups),reverse=True),
                sorted(((leaf[2],len(leaf[3])) for leaf in t.values()),reverse=True))

    best=min(map(rank,secure))
    return legal,base,bounds,secure,[t for t in secure if rank(t)==best]


def verify_minimum(proof,missing):
    # The independent verifier varies all remaining primitive records, including null.
    worlds=proof["worlds"]
    sources=sorted({p for _,pairs in worlds for p,u in pairs})
    columns=[dict(successorOf=p) for p in sources]
    columns.extend(dict(opened=a,present=b) for a in range(2) for b in range(2))
    data=[]
    for mask,pairs in worlds:
        data.append([dict(pairs).get(p) for p in sources]+
                    [int(mask,16) >> (66*i) & 1 for i in range(4)])
    return columns,data


def check_questions(proof,missing,rows,offers):
    columns,data=verify_minimum(proof,missing)
    labels=missing["metrics"]
    assert labels==tuple(sorted(k for k,v in proof["claims"].items()
                               if k.startswith("prior") and len(v)>1))
    index={}
    for (alt,pairs),r in rows:
        index[alt,wire(pairs)]=tuple(r[k] for k in labels)
    outcomes=[]
    for (mask,pairs),row in zip(proof["worlds"],data,strict=True):
        alt=row[-3]+2*row[-2] if len(proof["rule"]["masks"])>1 else 0
        outcomes.append(index[alt,wire(pairs)])
    def sufficient(indices):
        return len({tuple(line[i] for i in indices) for line in data})==len({
            tuple(line[i] for i in indices)+(result,) for line,result in zip(data,outcomes,strict=True)})
    chosen=[columns.index(q) for q in missing["proposed"]]
    assert sufficient(chosen)
    if chosen:
        assert not any(sufficient(subset) for subset in combinations(range(len(columns)),len(chosen)-1))
    if missing["indistinguishable"]:
        i,j=missing["indistinguishable"]
        assert outcomes[i]!=outcomes[j]
        from reference import _positive
        for o in offers:
            if o["purpose"]=="report":
                assert _positive(proof["worlds"][i],o["test"])==_positive(proof["worlds"][j],o["test"])


def execute(worker,x,replies,trace=False):
    menu={o["id"]:o for o in x["menu"]}
    x=dict(x,answers={},now=0,budget=2)
    while True:
        decision=worker(x,{})
        if "ask" not in decision:
            assert "hold" not in decision,decision
            if trace:
                missing={}
                certify(x,decision,{},explain=True,records=missing)
                return tuple(x["answers"]),decision,missing
            certify(x,decision,{})
            return tuple(x["answers"])
        q=decision["ask"]
        o=menu[q]
        assert q not in x["answers"] and o["purpose"]=="report"
        x["answers"][q]=replies[q]
        x["now"]+=o["delay"]
        x["budget"]-=o["cost"]
        assert x["budget"]>=0 and x["now"]<=2 and x["now"]<o["until"]


def check_tree(worker,x,legal,options):
    policies=options
    # A fresh worker sees the input and the actual prefix only.
    for v in options[0]:
        replies=dict(zip((o["id"] for o in legal),v,strict=True))
        path=execute(worker,x,replies)
        policies=[p for p in policies if p[v][3]==path]
        assert policies,(x["period"],v,path)
    return policies[0]


def summarize(path,wave):
    counts=Counter()
    for cell,ledger in ledgers(path,wave):
        for task,party,month,rev in due():
            claims=ledger["history"][task][-1]["body"]["claims"]
            if all(len(v)==1 for k,v in claims.items() if k.startswith("prior")):
                continue
            rows,offers,vault=expected(ledger,party,month,rev)
            x=raw_snapshot(ledger,party,month,rev)
            legal,base,bounds,secure,options=oracle(rows,offers)
            actual=tuple(vault[o["id"]] for o in legal)
            old=base[actual]
            assert execute(solve,x,vault)==old[3]
            y=dict(x,objective="protected-v1")
            table=check_tree(solve,y,legal,options)
            other=check_tree(competing,y,legal,options)
            moves,proof,missing=execute(solve,y,vault,trace=True)
            check_questions(proof,missing,rows,offers)
            leaf=table[actual]
            assert leaf[3]==moves
            counts["tasks"]+=1
            counts["patterns"]+=len(table)
            counts["oldCost"]+=old[2]
            counts["protectedCeiling"]+=max(len(p[actual][0]) for p in secure)-len(old[0])
            counts["oracle"]+=bounds[actual]-len(old[0])
            counts["oldWorstLoss"]+=max(bounds[v]-len(o[0]) for v,o in base.items())
            counts["newWorstLoss"]+=max(bounds[v]-len(o[0]) for v,o in table.items())
            for name,plan in (("engine",table),("rival",other)):
                result=plan[actual]
                counts[name+"Gain"]+=len(result[0]-old[0])
                counts[name+"Other"]+=len(result[1]-old[1])
                counts[name+"Cost"]+=result[2]
                counts[name+"Waste"]+=int(old[2]<result[2] and old[0]==result[0])
                counts[name+"RootChange"]+=int(min(map(utility,plan.values()))<min(map(utility,base.values())))
            counts["rules"]+=sum("opened" in q for q in missing["proposed"])
            counts["registers"]+=sum("successorOf" in q for q in missing["proposed"])
            counts["unanswerableTasks"]+=int(bool(missing["indistinguishable"]))
            counts["open"]+=len(missing["metrics"])
            if bounds[actual]>len(old[0]) or cell==("csv","catalog","fragment"):
                print("ROUTE",wave,"/".join(cell),task,wire(dict(old=old[3],new=moves,
                      gain=sorted(leaf[0]-old[0]),miss=bounds[actual]-len(leaf[0]),missing=missing)).decode())
    print("IMPACT",wave,wire(counts).decode())


if __name__=="__main__":
    for n,path in enumerate(sys.argv[1:],1):
        summarize(path,n)
