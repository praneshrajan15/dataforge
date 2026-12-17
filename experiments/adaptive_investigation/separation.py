"""Primal proofs by enumerating partial assignments to a binary routing tree."""
from functools import lru_cache
from itertools import combinations, product
import json


def prove(depth, rounds):
    count = 2**depth-1

    @lru_cache(None)
    def best(fixed, left):
        facts = dict(fixed)

        def values(i):
            if 2*i+1 >= count:
                return {facts[i]} if i in facts else {0,1}
            if i in facts:
                return values(2*i+1+facts[i])
            return values(2*i+1) | values(2*i+2)

        labels = values(0)
        if len(labels) == 1:
            return 2**(count-len(fixed)), labels.pop()
        top = (0, None)
        if not left:
            return top
        for size in range(1,depth-len(fixed)+1):
            for batch in combinations(sorted(set(range(count))-facts.keys()),size):
                branches = []
                mass = 0
                for bits in product(range(2),repeat=size):
                    n,child = best(tuple(sorted(fixed+tuple(zip(batch,bits)))),left-1)
                    mass += n
                    branches.append(child)
                if mass > top[0]:
                    top = mass, {"read":list(batch),"children":branches}
        return top

    score, tree = best((),rounds)
    best.cache_clear()
    return {"depth":depth,"rounds":rounds,"resolved":score,"strategy":tree}


if __name__ == "__main__":
    for depth in (2,3,4):
        for rounds in range(1,depth+1):
            print(json.dumps(prove(depth,rounds),separators=(",",":")))
