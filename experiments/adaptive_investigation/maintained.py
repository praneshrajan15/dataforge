"""Independent recursive SQL rebuild and Python scheduler with a Pareto frontier."""
from functools import lru_cache
from itertools import combinations, product

from native import ingest
from psycopg.types.json import Jsonb

from dataforge.reports.assurance.protocol import must

SQL = """
WITH RECURSIVE
  owners AS (SELECT unnest(%(owners)s::text[]) AS unit),
  inputs AS (SELECT key, value::int AS units FROM jsonb_each_text(%(prices)s)),
  worlds AS (SELECT generate_series(0,(1 << %(size)s)-1) AS id),
  descend(id,key,expr) AS (
    SELECT id,key,value FROM worlds CROSS JOIN jsonb_each(%(rules)s)
    UNION ALL
    SELECT id,key,expr -> (1+((id >> ((%(cols)s::jsonb ->> (expr->>0))::int)) & 1))
    FROM descend WHERE jsonb_typeof(expr)='array'
  ),
  leaves AS (SELECT id,key,expr #>> '{}' AS unit,units FROM descend JOIN inputs USING(key)
             WHERE jsonb_typeof(expr)='string'),
  legal AS (SELECT id FROM leaves GROUP BY id
            HAVING count(*)=(SELECT count(*) FROM inputs)
               AND bool_and(unit=ANY(%(owners)s))
               AND count(DISTINCT unit) FILTER(WHERE key=ANY(%(group)s::text[]))<=1),
  totals AS (SELECT id,unit,coalesce(sum(units),0) AS amount FROM legal CROSS JOIN owners
             LEFT JOIN leaves USING(id,unit) GROUP BY id,unit)
SELECT id,array_agg(amount ORDER BY array_position(%(owners)s::text[],unit))
FROM totals GROUP BY id
HAVING bool_and(amount BETWEEN coalesce((%(bounds)s::jsonb -> unit ->> 0)::int,0)
                           AND coalesce((%(bounds)s::jsonb -> unit ->> 1)::int,2147483647))
"""


def project(db,grant,event,facts):
    inputs = ingest(db,grant,event)
    indexes = {k:i for i,k in enumerate(sorted(facts))}
    prices = {k:a+manual+(credit if settled==0 else 0)
              for k,(a,credit,settled,manual) in inputs.items()}
    records = db.execute(SQL,{"owners":grant["successors"],"prices":Jsonb(prices),
                              "size":len(facts),"rules":Jsonb(event["rules"]),
                              "cols":Jsonb(indexes),"group":event["together"],
                              "bounds":Jsonb(event["bounds"])}).fetchall()
    must(records,"contradictory evidence")
    return {number:tuple(amounts) for number,amounts in records}


def schedule(grant,event,facts,records,start,allowance):
    names = sorted(facts)
    times = sorted(set(event["due"].values()))
    horizon = event["at"]+grant["sla"]

    @lru_cache(None)
    def plans(ids,clock,balance):
        projections = {n:{records[w][i] for w in ids} for i,n in enumerate(grant["successors"])}
        counts = dict.fromkeys(times,0)
        for case in event["prior"]:
            deadline = event["due"][case["id"]]
            truths = {v>=case["threshold"] for v in projections[case["entity"]]}
            counts[deadline] += int(len(truths)==1 and clock<=deadline)
        exact = sum(len(col)==1 for col in projections.values()) if clock<=horizon else 0
        frontier = {(*counts.values(),exact,0,0):[]}
        for i,key in enumerate(names):
            item = facts[key]
            then = max(item["opens"],clock)+item["delay"]
            price = item["cost"]
            if (item["state"]!="active" or item["retain"]<grant["audit_until"]
                    or item["purpose"]!=grant["investigation"]["purpose"] or balance<price
                    or then>=item["until"] or then>=grant["expires"] or then>horizon):
                continue
            yes = frozenset(v for v in ids if v & (1<<i))
            if not yes or yes==ids:
                continue
            a = plans(ids-yes,then,balance-price)
            b = plans(yes,then,balance-price)
            for u,v in product(a,b):
                row = [min(x,y) for x,y in zip(u,v,strict=True)]
                row[-2] -= price
                row[-1] -= 1
                if any(all(x>=y for x,y in zip(s,row,strict=True)) for s in frontier):
                    continue
                frontier = {s:p for s,p in frontier.items()
                            if any(x>y for x,y in zip(s,row,strict=True))}
                frontier[tuple(row)] = [key,a[u],b[v]]
        return frontier

    policies = plans(frozenset(records),start,allowance)
    best = max(policies)
    return {"tree":policies[best],"guarantee":list(best[:-2]),"cost":-best[-2],"reads":-best[-1]}


def report(grant,event,facts,records,answers):
    fields = sorted(facts)
    selected = {i:v for i,v in records.items()
                if all((i>>fields.index(k))&1==b for k,b in answers.items())}
    must(selected,"impossible answer")
    ranges = {}
    exact = {}
    for pos,name in enumerate(grant["successors"]):
        vals = {v[pos] for v in selected.values()}
        ranges[name] = [min(vals),max(vals)]
        if len(vals)==1:
            exact[name] = min(vals)
    impact = {}
    for prior in event["prior"]:
        results = {(v>=prior["threshold"])==prior["outcome"] for v in ranges[prior["entity"]]}
        impact[prior["id"]] = ("uncertain" if len(results)>1 else
                               "unchanged" if True in results else "changed")
    amounts = set(selected.values())
    masks = {a^b for a,b in combinations(selected,2) if selected[a]!=selected[b]}
    solutions = (s for n in range(len(fields)+1) for s in combinations(range(len(fields)),n))
    chosen = next(s for s in solutions if all(sum(1<<j for j in s)&m for m in masks))
    return ({"total":sum(min(amounts)),"exact":exact,"bounds":ranges,"impact":impact},
            {"possible":len(selected),"alternatives":[list(min(amounts)),list(max(amounts))],
             "missing":[fields[i] for i in chosen]})


if __name__ == "__main__":
    import sys
    from pathlib import Path

    from dataforge.reports.investigation.transport import operate

    for _ in operate(Path(sys.argv[1]),sys.argv[2],"--once" in sys.argv,(project,schedule,report)):
        pass
