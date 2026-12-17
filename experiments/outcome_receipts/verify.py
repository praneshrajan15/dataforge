"""Offline detached replay of public synthetic receipts. No project imports."""

import hashlib
import json
import random
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",",":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read(packet,public):
    raw = canonical(packet["body"])
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(
        bytes.fromhex(packet["signature"]),raw)
    return json.loads(raw)


def reference(seed):
    rng = random.Random(seed)
    names = rng.sample(["north","east","west","south","centre"],2)
    left = rng.randrange(48,58)
    right = rng.randrange(25,43)
    block = rng.randrange(8,14)
    original = left+block,right
    # Independently construct the revised statements from economic movements.
    first = (left,right+block)
    edited = (left+2,right+block)
    unclear = (left+block+2,right)
    after = (left+2,right+block+3)
    alternatives = [[original],[original,first],[first],[edited],[edited],
                    [edited,unclear],[edited],[after]]
    for n,possibilities in enumerate(alternatives,1):
        bounds = {label:[min(items),max(items)] for label,items in
                  zip(names,zip(*possibilities,strict=True),strict=True)}
        decisions = {}
        for label,pos,limit in [("continuity",0,left-4),("review",0,left+6),
                                ("allocation",1,right+4)]:
            changes = {(world[pos]>=limit) != (original[pos]>=limit) for world in possibilities}
            decisions[label] = "uncertain" if len(changes)>1 else (
                "changed" if True in changes else "unchanged")
        yield n,{"bounds":bounds,"total":sum(possibilities[0]),"impact":decisions,
                 "exact":{label:lo for label,(lo,hi) in bounds.items() if lo==hi}}


def verify(filename, owner, scored):
    entries = [json.loads(line) for line in filename.read_text().splitlines()]
    meta = entries[0]
    assert meta["revision"] == scored and meta["commitment"] == digest(meta["seed"])
    oracle = dict(reference(meta["seed"]))
    arms = {}
    for role in ("engine","incumbent"):
        assert meta[role][0] == owner
        mandate = read(meta[role][1],owner)
        assert mandate["installation"] == role and mandate["limit"] == 8
        assert mandate["schedule"] == list(range(1,72,10)) and mandate["sla"] == 8
        assert set(mandate["formats"]) == ({"sql","xlsx","csv"} if meta["format"]=="linked"
                                           else {meta["format"]})
        assert mandate["pinned"] == (meta["start"]=="supplied")
        assert "recover" in mandate["rights"] and "withdraw" in mandate["rights"]
        assert mandate["publisher"] != mandate["receiver"] != mandate["witness"]
        seen,proofs,per_revision = {},{},{}
        previous = ""
        score = Counter()
        for arm,receipt,observation,value in entries[1:]:
            if arm!=role:
                continue
            rec = read(receipt,mandate["receiver"])
            obs = read(observation,mandate["witness"])
            n,reader = key = rec["revision"],rec["reader"]
            assert reader in ("archive","decision","dashboard")
            assert rec["mandate"] == digest(mandate)
            assert previous == rec["previous"] and key not in seen
            previous = digest(receipt)
            assert previous == obs["ticket"] and obs["value"]==rec["value"]==digest(value)
            assert oracle[n] == value
            assert per_revision.setdefault(n,(rec["source"],rec["files"])) == (
                rec["source"],rec["files"])
            issued = 10*n-9
            assert issued<=rec["at"]<=obs["at"]<=issued+8+(10 if n==4 else 0)
            if n==4:
                assert rec["at"]>=41
            if n==6:
                assert rec["at"]>=53
            score["late" if obs["at"]>issued+8 else "on_time"] += 1
            seen[key] = value
            proofs[key] = (receipt,observation)
        required = {(n,r) for n in oracle for r in ["archive","decision","dashboard"]
                    if (n,r)!=(4,"dashboard")}
        assert set(seen)==required and len(entries)==47
        assert len({source for source,_ in per_revision.values()}) == 8
        assert digest(proofs[1,"archive"][0]) != read(
            proofs[2,"archive"][1],mandate["witness"])["ticket"]
        sample,obs = proofs[1,"archive"]
        tampered = deepcopy(sample)
        tampered["body"]["value"]="c"*64
        try:
            read(tampered,mandate["receiver"])
        except InvalidSignature:
            pass
        else:
            raise AssertionError("forged history")
        assert read(obs,mandate["witness"])["ticket"] != digest(tampered)
        arms[role] = (seen,score)
    assert arms["engine"]==arms["incumbent"]
    print("REPLAY",meta["job"],meta["format"],meta["start"],arms["engine"][1])
    impact = Counter(status for (_,reader),entry in arms["engine"][0].items()
                     if reader=="decision" for status in entry["impact"].values())
    return (meta["format"],meta["start"]),arms["engine"][1],impact


def main():
    assert not sys.flags.optimize
    folder = Path(__file__).parent
    manifest = json.loads((folder/"manifest.json").read_bytes())
    totals = Counter()
    decisions = Counter()
    cases = set()
    for filename,owner in manifest["keys"].items():
        case,score,impact = verify(folder/filename,owner,manifest["scored"])
        assert case not in cases
        cases.add(case)
        totals.update(score)
        decisions.update(impact)
    assert cases == {(f,s) for f in ("linked","sql","xlsx","csv") for s in ("supplied","catalog")}
    assert totals == Counter(on_time=168,late=16)
    assert decisions == Counter(unchanged=80,changed=80,uncertain=32)
    print("DECISIONS PER ARM",decisions)
    print("PER ARM",totals,"signed receipts and independent observations verified")


if __name__=="__main__":
    main()
