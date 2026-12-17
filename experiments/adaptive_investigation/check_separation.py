"""Independent dual bound over bitsets of histories. No generator imports."""
import json
import sys
from functools import lru_cache
from itertools import combinations
from copy import deepcopy


def audit(d, certificates):
    n = 2**d-1
    full = (1 << (1 << n)) - 1
    masks = [full // ((1 << (1 << i))+1) << (1 << i) for i in range(n)]
    truth = bytearray((2**n+7)//8)
    for world in range(1 << n):
        register = 1
        for _ in range(d):
            bit = (world >> (register-1)) & 1
            register = 2*register+bit
        truth[world//8] |= bit << (world%8)
    yes = int.from_bytes(truth,"little")

    def partition(possible, batch):
        groups = [possible]
        for i in batch:
            groups = [g & m for g in groups for m in (full ^ masks[i],masks[i])]
        return groups

    @lru_cache(None)
    def upper(possible, budget, rounds):
        if not possible & yes or not possible & (full ^ yes):
            return possible.bit_count()
        if not rounds or not budget:
            return 0
        options = [i for i,m in enumerate(masks) if 0 < (m & possible) < possible]
        return max(sum(upper(x,budget-k,rounds-1) for x in partition(possible, batch))
                   for k in range(1,budget+1) for batch in combinations(options,k))

    def check(node, possible, budget, rounds):
        if node is None:
            return 0
        if type(node) is int:
            assert node in (0,1) and not possible & (yes if node==0 else full ^ yes)
            return possible.bit_count()
        batch = node["read"]
        assert rounds and 0 < len(batch) <= budget and set(batch) <= set(range(n))
        groups = partition(possible,batch)
        assert all(groups) and len(node["children"]) == len(groups)
        return sum(check(child,g,budget-len(batch),rounds-1)
                   for g,child in zip(groups,node["children"],strict=True))

    for r in range(1,d+1):
        doc = certificates[d,r]
        optimum = upper(full,d,r)
        assert check(doc["strategy"],full,d,r) == doc["resolved"] == optimum
        if d == 3:
            assert optimum == (32,64,128)[r-1]
        print("OPTIMUM",d,r,optimum,full.bit_count(),"states",upper.cache_info().currsize)
        for field,bad in (("read",[n]),("children",[]),("read",[0]*(d+1))):
            changed = deepcopy(doc["strategy"])
            changed[field] = bad
            try:
                check(changed,full,d,r)
            except AssertionError:
                continue
            raise AssertionError("accepted damaged strategy")
    assert check(0,full ^ yes,0,0)+check(1,yes,0,0) == full.bit_count()
    assert all((world & yes == world or not world & yes) for world in partition(full,range(n)))
    upper.cache_clear()


if __name__ == "__main__":
    assert not sys.flags.optimize
    documents = [json.loads(line) for line in sys.stdin]
    assert len(documents) == 9
    for depth in (2,3,4):
        audit(depth,{(doc["depth"],doc["rounds"]):doc for doc in documents})
