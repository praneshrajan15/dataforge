"""Read-only proof replay. Reconstruct alternatives independently from component paths."""
from functools import lru_cache
from itertools import combinations, product

from ..assurance.protocol import must


def reference(grant,event,facts,rows):
    names = grant["successors"]
    keys = sorted(facts)
    assignments = tuple(range(2**len(keys)))
    partitions = {k:{v for v in assignments if v & (1<<i)} for i,k in enumerate(keys)}
    placements = {v:{} for v in assignments}

    def expand(rule,subset):
        if isinstance(rule,str):
            must(rule in names,"invalid terminal")
            for v in subset:
                placements[v][component] = rule
        else:
            key,zero,one = rule
            expand(zero,subset-partitions[key])
            expand(one,subset & partitions[key])

    prices = {}
    for component,base,credit,settled,manual in rows:
        expand(event["rules"][component],set(assignments))
        prices[component] = base+manual+(0 if settled else credit)
    states = {}
    for v,place in placements.items():
        if len({place[k] for k in event["together"]})>1:
            continue
        pair = {n:sum(prices[k] for k in place if place[k]==n) for n in names}
        if all(lo<=pair[n]<=hi for n,(lo,hi) in event["bounds"].items()):
            changed = {p["id"]:(pair[p["entity"]]>=p["threshold"])!=p["outcome"]
                       for p in event["prior"]}
            states[v] = pair,changed
    must(states,"contradictory evidence")
    return partitions,states


def certify(grant,event,facts,rows,start,allowance,proof,observations,delivered=None):
    partitions,states = reference(grant,event,facts,rows)
    windows = sorted(set(event["due"].values()))
    horizon = event["at"]+grant["sla"]
    width = len(windows)+1

    def stop(pool,clock):
        common = [len({states[v][0][k] for v in pool})==1 for k in grant["successors"]]
        marks = [sum(due==t and clock<=due and len({states[v][1][k] for v in pool})==1
                     for k,due in event["due"].items()) for t in windows]
        return (*marks,sum(common) if clock<=horizon else 0,0,0)

    def moves(pool,clock,budget):
        for key,f in facts.items():
            after = max(clock,f["opens"])+f["delay"]
            yes = pool.intersection(partitions[key])
            if (yes and yes!=pool and f["purpose"]==grant["investigation"]["purpose"]
                    and f["state"]=="active" and f["retain"]>=grant["audit_until"]
                    and after<grant["expires"] and after<f["until"] and after<=horizon
                    and budget>=f["cost"]):
                yield key,(pool-yes,yes),after,budget-f["cost"]

    def combine(a,b,price):
        lower = tuple(map(min,a,b))
        return (*lower[:width],lower[-2]-price,lower[-1]-1)

    @lru_cache(None)
    def scores(pool,clock,budget):
        options = {stop(pool,clock)}
        for key,(l,r),after,balance in moves(pool,clock,budget):
            options.update(combine(a,b,budget-balance)
                           for a,b in product(scores(l,after,balance),scores(r,after,balance)))
        return options

    def replay(node,pool,clock,budget):
        if node==[]:
            return stop(pool,clock)
        must(isinstance(node,list) and len(node)==3,"missing strategy branch")
        for key,(l,r),after,balance in moves(pool,clock,budget):
            if node[0]==key:
                return combine(replay(node[1],l,after,balance),replay(node[2],r,after,balance),
                               budget-balance)
        raise ValueError("forbidden investigation")

    pool = frozenset(states)
    score = replay(proof["tree"],pool,start,allowance)
    must(score==(*proof["guarantee"],-proof["cost"],-proof["reads"])
         and max(scores(pool,start,allowance))==score,"unsupported guarantee or false impossibility")
    clock,budget,node = start,allowance,proof["tree"]
    for obs in observations:
        must(node and node[0]==obs["key"] and type(obs["bit"]) is int and obs["bit"] in (0,1),
             "off-policy evidence")
        item = facts[obs["key"]]
        clock = max(clock,item["opens"])+item["delay"]
        budget -= item["cost"]
        must(obs["at"]==clock and obs["cost"]==item["cost"],"incorrect debit")
        part = partitions[obs["key"]]
        pool = pool & part if obs["bit"] else pool-part
        node = node[1+obs["bit"]]
    must(pool, "observations contradict admissible allocations")
    if delivered is None:
        return node,clock
    must(node==[],"unfinished investigation")
    result,explanation = delivered
    vectors = {tuple(states[v][0].values()) for v in pool}
    limits = {k:[min(col),max(col)] for k,col in zip(grant["successors"],
                                                     zip(*vectors,strict=True),strict=True)}
    decisions = {}
    for k in event["due"]:
        labels = {"changed" if states[v][1][k] else "unchanged" for v in pool}
        decisions[k] = labels.pop() if len(labels)==1 else "uncertain"
    must(result=={"total":sum(min(vectors)),"impact":decisions,"bounds":limits,
                  "exact":{k:a for k,(a,b) in limits.items() if a==b}}, "unsupported result")
    differences = {a^b for a,b in combinations(pool,2) if states[a][0]!=states[b][0]}
    keys = sorted(facts)
    def separates(indices):
        mask = sum(1<<i for i in indices)
        return all(d & mask for d in differences)
    need = explanation["missing"]
    must(separates([keys.index(k) for k in need]) and
         not any(separates(s) for size in range(len(need))
                 for s in combinations(range(len(keys)),size)), "minimum evidence set")
    must(explanation["possible"]==len(pool) and
         explanation["alternatives"]==[list(min(vectors)),list(max(vectors))],"false witnesses")
    return node,clock
