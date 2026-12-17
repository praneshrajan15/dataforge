"""Detached adjudication of the signed public record. No engine or rival imports."""
import hashlib
import json
import sys
from collections import Counter
from itertools import permutations, product
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).parent


def wire(v):
    return json.dumps(v,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def sha(v):
    return hashlib.sha256(wire(v)).hexdigest()


def verify(packet,key):
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))
    public.verify(bytes.fromhex(packet["signature"]),wire(packet["body"]))
    return packet["body"]


def calculate(case,owners,known):
    keys = list(case["registers"].keys()-known.keys())
    possibilities = set()
    for bits in product(range(2),repeat=len(keys)):
        facts = known | dict(zip(keys,bits,strict=True))
        sums = dict.fromkeys(owners,0)
        places = {}
        for k,amount in case["components"].items():
            term = case["rules"][k]
            while type(term) is list:
                test,no,yes = term
                term = yes if facts[test] else no
            places[k] = term
            sums[term] += amount
        if len({places[k] for k in case["together"]})>1:
            continue
        if all(lo<=sums[k]<=hi for k,(lo,hi) in case["bounds"].items()):
            possibilities.add(tuple(sums.values()))
    bounds = {owner:[min(column),max(column)] for owner,column in
              zip(owners,zip(*possibilities,strict=True),strict=True)}
    impact = {}
    for p in case["prior"]:
        a,b = bounds[p["entity"]]
        mark = p["threshold"]
        impact[p["id"]] = ("uncertain" if a<mark<=b else
                           "unchanged" if (a>=mark)==p["outcome"] else "changed")
    return {"bounds":bounds,"exact":{o:a for o,(a,b) in bounds.items() if a==b},
            "impact":impact,"total":sum(case["components"].values())}


def compare_fixed(case,grant,known,counts):
    """Supplementary control. One fixed ordered list of reads, no response-dependent choices."""
    fs = case["registers"]
    owners = grant["successors"]
    allowed = grant["investigation"]["purpose"]
    ages = sorted(case["due"].values())
    assert len(set(ages))==3
    ids = sorted(case["due"],key=case["due"].get)
    full = [dict(zip(fs,values,strict=True)) for values in product([0,1],repeat=len(fs))]
    table = []
    for facts in full:
        result = calculate(case,owners,facts)
        table.append(tuple(result["impact"][i] for i in ids)+tuple(result["exact"][k] for k in owners))

    def meet(rows):
        return tuple(map(min,*rows)) if len(rows)>1 else rows[0]

    def benefit(pool,t):
        fixed = [len({table[w][i] for w in pool})==1 for i in range(5)]
        return tuple(int(fixed[i] and t<=age) for i,age in enumerate(ages))+(
            sum(fixed[3:]) if t<=case["at"]+grant["sla"] else 0,)

    def read(k,t):
        f = fs[k]
        finish = max(t,f["opens"])+f["delay"]
        if (f["state"]!="active" or f["purpose"]!=allowed or f["retain"]<grant["audit_until"]
                or finish>=min(grant["expires"],f["until"]) or finish>case["at"]+grant["sla"]):
            return None
        return finish

    def walk(node,pool,t,money,depth):
        if node==[]:
            return (*benefit(pool,t),-money,-depth)
        key,zero,one = node
        after = read(key,t)
        money += fs[key]["cost"]
        assert after is not None and money<=case["cap"]
        branches = [[i for i in pool if full[i][key]==j] for j in (0,1)]
        assert all(branches)
        return meet([walk(child,subset,after,money,depth+1)
                     for child,subset in zip([zero,one],branches,strict=True)])

    plan = case["strategy"]
    value = walk(plan["tree"],range(len(full)),case["opened"],0,0)
    assert value==(*plan["guarantee"],-plan["cost"],-plan["reads"])
    # A different proof of optimality. Check feasibility of a strict improvement
    # in each objective, relaxing all lower priorities. No hidden replies used.
    def feasible(goal,cap,limit,ban=None):
        def search(pool,t,funds,remaining):
            if all(x>=y for x,y in zip(benefit(pool,t),goal,strict=True)):
                return True
            if not remaining or not funds:
                return False
            for name in fs:
                cost = fs[name]["cost"]
                if name==ban or cost>funds:
                    continue
                after = read(name,t)
                if after is None:
                    continue
                left = [i for i in pool if not full[i][name]]
                if not left or len(left)==len(pool):
                    continue
                if search(left,after,funds-cost,remaining-1):
                    right = [i for i in pool if full[i][name]]
                    if search(right,after,funds-cost,remaining-1):
                        return True
            return False
        return search(range(len(full)),case["opened"],cap,limit)

    target = value[:4]
    for i,upper in enumerate((1,1,1,2)):
        if target[i]<upper:
            stricter = (*target[:i],target[i]+1,*([0]*(3-i)))
            assert not feasible(stricter,case["cap"],len(fs))
    if plan["cost"]:
        assert not feasible(target,plan["cost"]-1,len(fs))
        assert not feasible(target,plan["cost"],plan["reads"]-1)

    observed = calculate(case,owners,known)
    for key in known:
        reduced = {k:v for k,v in known.items() if k!=key}
        if calculate(case,owners,reduced)==observed:
            counts["redundant_on_path"] += 1
            if not feasible(target,case["cap"],len(fs),key):
                counts["required_before_replies"] += 1
            elif not feasible(target,plan["cost"],plan["reads"],key):
                counts["required_at_same_cost"] += 1
            else:
                counts["replaceable"] += 1

    # Distinguish an epistemic limit from a policy tradeoff. Find histories
    # with opposite conclusions that agree on every source allowed by purpose.
    remaining = [i for i,w in enumerate(full) if all(w[k]==v for k,v in known.items())]
    usable = [k for k,f in fs.items() if f["purpose"]==allowed and f["state"]=="active"
              and f["retain"]>=grant["audit_until"]]
    # Post-score diagnostic. At the time the planner elected to stop, how many
    # remaining possible histories could a further experiment resolve? Preserve
    # all already-guaranteed outcomes. Never infer which hidden history occurred.
    def opportunity(index):
        def best(pool,t,funds,reads):
            attained = benefit(pool,t)
            if any(x<y for x,y in zip(attained,target,strict=True)):
                return -1
            if attained[index]:
                return len(pool)
            maximum = 0
            if funds<=0 or reads<=0 or t>=ages[index]:
                return maximum
            for name,item in fs.items():
                after = read(name,t)
                if after is None or item["cost"]>funds:
                    continue
                groups = [[w for w in pool if full[w][name]==bit] for bit in (0,1)]
                if not all(groups):
                    continue
                scores = [best(part,after,funds-item["cost"],reads-1) for part in groups]
                if min(scores)>=0:
                    maximum = max(maximum,sum(scores))
            return maximum

        when = case["opened"]
        spent = 0
        for key in known:
            when = read(key,when)
            spent += fs[key]["cost"]
        # No earlier branch can be changed. Extra rights are never exercised.
        same = best(remaining,when,plan["cost"]-spent,plan["reads"]-len(known))
        more = best(remaining,when,case["cap"]-spent,len(fs)-len(known))
        assert 0<=same<=more<len(remaining)
        if same:
            counts["contingent_at_same_cost"] += 1
        elif more:
            counts["contingent_with_extra_access"] += 1
        else:
            counts["no_resolving_continuation"] += 1
        if more:
            print("CONDITIONAL",grant["installation"],case["rev"],ids[index],
                  "possible histories",len(remaining),"same access",same,"extra access",more)

    for i,decision in enumerate(ids):
        if observed["impact"][decision]!="uncertain":
            continue
        opportunity(i)
        signatures = {}
        for w in remaining:
            signature = tuple(full[w][k] for k in usable)
            signatures.setdefault(signature,set()).add(table[w][i])
        if any(len(s)>1 for s in signatures.values()):
            counts["indistinguishable"] += 1
        elif not feasible(tuple(int(i==j) for j in range(4)),case["cap"],len(fs)):
            counts["no_guarantee_within_limits"] += 1
        else:
            counts["individual_tradeoff"] += 1
    fixed = None
    for n in range(case["cap"]+1):
        for seq in permutations(fs,n):
            cost = sum(fs[k]["cost"] for k in seq)
            if cost>case["cap"]:
                continue
            at = case["opened"]
            for key in seq:
                at = read(key,at)
                if at is None:
                    break
            if at is None:
                continue
            parts = {}
            for i,world in enumerate(full):
                parts.setdefault(tuple(world[k] for k in seq),[]).append(i)
            score = (*meet([benefit(g,at) for g in parts.values()]),-cost,-n)
            if fixed is None or score>fixed:
                fixed = score
    assert value>=fixed
    return value[:-2]>fixed[:-2]


def validate(role,items,mode,fmt):
    roots = [data for kind,data in items if kind=="ROOT"]
    (owner,packet), = roots
    grant = verify(packet,owner)
    assert grant["installation"]=="inquiry"+role and grant["pinned"]==(mode=="supplied")
    assert set(grant["formats"])==({"sql","csv","xlsx"} if fmt=="linked" else {fmt})
    assert grant["schedule"]==[1,11,21,31,36,51,61,71] and grant["sla"]==8
    assert {"read","lookup","publish","retain","recover","withdraw"}<=set(grant["rights"])
    policy = grant["investigation"]
    assert policy["caps"]==[3]*8 and policy["budget"]==24
    assert len({owner,policy["key"],grant["receiver"],grant["witness"],grant["publisher"]})==5
    counts = Counter()
    records = [verify(data,grant["publisher"]) for kind,data in items if kind=="RECORD"]
    assert [e["rev"] for e in records]==list(range(1,9))
    requests = [data for kind,data in items if kind=="READ"]
    assert all(1<=rev<=8 for rev,_,_,_ in requests)
    outputs = {}
    end = {}
    prev = ""
    for e in records:
        r = e["rev"]
        assert e["grant"]==sha(grant) and e["previous"]==prev
        assert e["at"]==grant["schedule"][r-1] and sha(e["prior"])==grant["prior_hash"]
        assert e["due"]=={p["id"]:e["at"]+p["within"] for p in e["prior"]}
        assert e["withdraws"]==(3 if r==6 else None)
        prev = e["source"]
        registers = e["registers"]
        plan = e["strategy"]
        node = plan["tree"]
        known = {}
        spent = 0
        when = e["opened"]
        assert when>=e["at"] and (r not in (4,5) or when>=42)
        last = ""
        for rev,step,q,response in requests:
            if rev!=r:
                continue
            assert step==len(known)+1 and q["grant"]==sha(grant)
            assert q["at"]==when and q["previous"]==last and q["event"]==prev
            assert q["plan"]==sha(plan) and node and q["key"]==node[0]
            k = q["key"]
            assert k not in known
            f = registers[k]
            assert f["purpose"]==policy["purpose"] and f["state"]=="active"
            assert f["origin"]==grant["publisher"] and f["edition"]==r
            assert f["period"]==grant["effective"] and f["retain"]>=grant["audit_until"]
            obs = verify(response,policy["key"])
            assert obs["request"]==sha(q) and obs["key"]==k and obs["grant"]==sha(grant)
            assert obs["cost"]==f["cost"] and obs["step"]==step and obs["bit"] in (0,1)
            when = max(when,f["opens"])+f["delay"]
            assert when==obs["at"]<min(f["until"],grant["expires"])
            spent += obs["cost"]
            last = sha(response)
            known[k] = obs["bit"]
            node = node[1+obs["bit"]]
        assert node==[] and e["basis"]["receipts"]==last and e["basis"]["proof"]==sha(plan)
        assert spent==e["basis"]["spent"]<=plan["cost"]<=policy["caps"][r-1]
        assert len(known)<=plan["reads"]
        outputs[r] = calculate(e,grant["successors"],known)
        end[r] = when
        counts.update(cost=spent,reads=len(known),guaranteed=sum(plan["guarantee"][:-1]))
        counts["stronger_than_fixed"] += int(compare_fixed(e,grant,known,counts))
    assert counts["cost"]<=policy["budget"]
    required = {(n,w) for n in outputs for w in ("archive","decision","dashboard")
                if (n,w)!=(4,"dashboard")}
    last = ""
    files = {}
    for kind,data in items:
        if kind!="RECEIPT":
            continue
        receipt,witness,value = data
        r = verify(receipt,grant["receiver"])
        w = verify(witness,grant["witness"])
        n,reader = r["revision"],r["reader"]
        required.remove((n,reader))
        assert r["previous"]==last and r["mandate"]==sha(grant)
        last = sha(receipt)
        assert w["ticket"]==last and w["value"]==r["value"]==sha(value)
        e = records[n-1]
        assert value==outputs[n] and r["source"]==e["source"]
        assert files.setdefault(n,r["files"])==r["files"]
        assert end[n]<=r["at"]<=w["at"]<grant["expires"]
        timely = w["at"]<=e["at"]+grant["sla"]
        assert timely==(n!=4)
        counts["observed"] += 1
        counts["on_time" if timely else "late"] += 1
        if reader=="decision":
            for key,label in value["impact"].items():
                counts[label] += 1
                counts["exact_decision_on_time"] += int(label!="uncertain" and w["at"]<=e["due"][key])
                counts["assessment_overdue"] += int(w["at"]>e["due"][key])
        else:
            counts["exact_allocation_on_time"] += int(timely and len(value["exact"])==2)
    assert not required
    return owner,outputs,counts


def main():
    assert not sys.flags.optimize
    manifest = json.loads((ROOT/"manifest.json").read_text())
    assert manifest["scored"]=="e768bbae34f7e99e0703471426f33e8db886ede4"
    scores = {"engine":Counter(),"incumbent":Counter()}
    seeds = set()
    labels = set()
    for fmt,mode in product(("sql","xlsx","csv","linked"),("supplied","catalog")):
        lines = (ROOT/f"{fmt}-{mode}.txt").read_text().splitlines()
        assert lines[0].startswith("COMMITMENT ") and lines[-1].startswith("REVEAL ")
        _,seed,group,start = lines[-1].split()
        assert (group,start)==(fmt,mode) and sha(seed)==lines[0].split()[1] and seed not in seeds
        seeds.add(seed)
        arms = {r:[] for r in scores}
        for line in lines[1:-1]:
            kind,role,raw = line.split(" ",2)
            assert kind in ("ROOT","READ","RECEIPT","RECORD")
            if kind!="ROOT":
                _,raw = raw.split(" ",1)
            arms[role].append((kind,json.loads(raw)))
        pair = {}
        for role,items in arms.items():
            owner,outputs,score = validate(role,items,mode,fmt)
            assert owner==manifest["owners"][fmt+"-"+mode]
            scores[role].update(score)
            print("AUDITED",fmt,mode,role,owner,dict(score))
            pair[role] = owner,outputs
        assert pair["engine"][0]==pair["incumbent"][0]
        labels.add(tuple(tuple(sorted(v["impact"].values())) for v in pair["engine"][1].values()))
        print("SAME_RESULTS",fmt,mode,pair["engine"]==pair["incumbent"])
    assert len(labels)>1
    print("DISTINCT_LABEL_SEQUENCES",len(labels))
    for name,score in scores.items():
        print("TOTAL",name,dict(score))


if __name__=="__main__":
    main()
