"""Replay signed service records independently of worker binaries and the original databases."""
import base64
import json
import re
import sys
import zlib
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import product
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from reporting_engine.ports import digest, wire


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "continuity"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "understanding"))
from judge import audit  # noqa: E402


def _read(path):
    grouped = defaultdict(list)
    draw = None
    for line in path.read_text().splitlines():
        if "Z DRAW " in line:
            assert draw is None
            draw = line.split("Z DRAW ")[1].split()
        if "Z SEALED " not in line:
            continue
        label = line.split("\t")[0]
        arm, field, index, value = line.split("Z SEALED ")[1].split()
        buffer = grouped[label, arm, field]
        assert len(buffer) == int(index)
        buffer.append(value)
    assert draw
    records = defaultdict(dict)
    for (name, arm, field), chunks in grouped.items():
        encoded = base64.b64decode("".join(chunks), validate=True)
        records[name, arm][field] = json.loads(zlib.decompress(encoded))
    return draw, records


def _canonical(data):
    # Ignore names, dates, order, and duplicate naming of the same graph.
    p, u = [r[0] for r in data["parents"]], [r[0] for r in data["units"]]
    from itertools import permutations
    return min(tuple(sorted(tuple(int([a,b] in data["edges"]) for a in order) for b in u))
               for order in permutations(p))


def validate(packets):
    ledger=packets["ledger"]
    assert ledger["grant"]==packets["grant"]
    assert ledger["pages"]==[packets[f"source{i}"] for i in range(1,8)]
    expected={"grant","prefix","ledger"}|{f"source{i}" for i in range(1,8)}
    delivered,receipts,reads=[],[],[]
    for task,(moves,answers,ticket,seen) in ledger["history"].items():
        delivered.append([task,ticket])
        receipts.append([task,seen])
        expected.add("observed"+task)
        assert packets["observed"+task]==seen
        for i,move in enumerate(moves,1):
            name=f"move{task}.{i}"
            expected.add(name)
            assert packets[name]==move
        for i,answer in enumerate(answers):
            reads.append([task,i,answer])
    assert expected==packets.keys()
    for field,rows in (("delivered",delivered),("receipts",receipts),("reads",reads)):
        assert sorted(packets["prefix"][field])==sorted(rows)
    return ledger


def challenge(original):
    for edit in ("missing","prior","scope","withdrawal","move","head","receipt"):
        ledger=deepcopy(original)
        task="Group/3/3"
        edition=ledger["history"][task]
        if edit=="missing":
            del ledger["history"]["Local/3/2"]
        elif edit=="prior":
            edition[3]["body"]["claims"]["priorT"]=[999]
        elif edit=="scope":
            ledger["grant"]["body"]["periods"]=[]
        elif edit=="withdrawal":
            ledger["pages"][3]=ledger["pages"][1]
        elif edit=="move":
            edition[0][0][0]["edit"]=1
        elif edit=="head":
            ledger["heads"].pop()
        else:
            edition[3]=ledger["history"]["Local/3/2"][3]
        try:
            audit(ledger)
        except (AssertionError,InvalidSignature,KeyError):
            continue
        raise AssertionError(edit)
    print("MUTANTS rejected 7 altered histories")


def replay(path,sha,wave):
    from materials import records
    draw,packets=_read(path)
    assert draw[:2]==[sha,str(wave)]
    print("REPLAY",*draw)
    seeds,owners,shapes=set(),set(),set()
    totals,splits=defaultdict(Counter),defaultdict(Counter)
    commitments={}
    expected=set(product(("csv","sql","xlsx","linked"),("catalog","supplied"),
                         ("closed","fragment"),("enginekeep","enginereset","rivalkeep","rivalreset")))
    for (job,arm),group in sorted(packets.items()):
        ledger=validate(group)
        if not owners:
            challenge(ledger)
        m,s,c=re.fullmatch(r"compare \((\w+) (\w+) (\w+)\)",job).groups()
        expected.remove((m,s,c,arm))
        seed=int(digest([draw[2],m,s])[:16],16)
        assert (m,s,c,seed,wave)==tuple(ledger[k] for k in ("medium","start","condition","seed","wave"))
        seeds.add(seed)
        grant=ledger["grant"]["body"]
        assert grant["owner"] not in owners and grant["db"]=="demo"+arm
        assert grant["retain"]==arm.endswith("keep")
        owners.add(grant["owner"])
        shapes.add(_canonical(records(wave,seed,3,"closed")[0]))
        counts=audit(ledger)
        value=counts.pop("sources")
        assert commitments.setdefault(job,value)==value
        counts["readers"]=counts["deliveries"]*len(grant["formats"])
        counts["recoveries"]=1
        counts["installations"]=1
        for task,(_,_,_,receipt) in ledger["history"].items():
            values=receipt["body"]["claims"]
            counts["full" if all(len(v)==1 for v in values.values()) else "partial"]=1+counts.get(
                "full" if all(len(v)==1 for v in values.values()) else "partial",0)
            if (m,s,c,arm)==("csv","catalog","closed","enginekeep"):
                print("SAMPLE",wave,task,wire(values).decode())
        totals[arm].update(counts)
        splits[arm,c].update(counts)
    assert not expected and len(owners)==64 and len(seeds)==8
    print("INCIDENTS",wave,len(seeds),"shapes",len(shapes))
    for (arm,c),t in sorted(splits.items()):
        print("SPLIT",wave,arm,c,wire(t).decode())
    for arm,t in sorted(totals.items()):
        print("AGGREGATE",wave,arm,wire(t).decode())
    return shapes


if __name__=="__main__":
    first,second=(replay(Path(path),sha,i) for i,(path,sha) in
                  enumerate(zip(sys.argv[1::2],sys.argv[2::2],strict=True),1))
    assert first.isdisjoint(second)
    print("AUDITED two waves with distinct March transfer graphs")
