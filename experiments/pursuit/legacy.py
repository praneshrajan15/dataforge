"""Reconstruct historical synthetic rows and ablate temporal evidence after admission."""

import csv
import io
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

from dataforge.evidence.authority import admit, wire
from dataforge.evidence.decision import decide
from dataforge.evidence.documents import index

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"field_trial"))
from draw import draw


def inspect(seed, family):
    item = draw(seed, family, Path("/tmp/unused.csv"))
    packet = item["packet"]
    grant = item["grant"]
    packet["materials"].extend(item["replies"].values())
    cap = admit(grant, wire(packet))
    rows = list(csv.DictReader(io.StringIO(item["data"])))
    col = grant["column"]
    facts = index(cap, col, list(rows[0]), grant["as_of"])
    # The temporal assignment table has interval changes for every trip.
    counts = Counter(f.origin for f in facts.facts if f.role=="history" and col in f.data)
    temporal, volume = counts.most_common(1)[0]
    assert volume > len(rows)
    without = replace(facts, facts=[f for f in facts.facts if f.origin != temporal])
    old, changed = Counter(), Counter()
    for row in rows:
        gold = item["gold"][row[cap.key]]
        before = decide(facts, row, int(row[cap.date]), col)
        after = decide(without, row, int(row[cap.date]), col)
        assert (before["action"]=="hold") == (gold["answer"] is None)
        if gold["answer"] is not None:
            assert before["new"] == gold["answer"]
        old[before["action"]]+=1
        if (before["action"],before["new"])!=(after["action"],after["new"]):
            assert after["action"]=="hold"
            changed[gold["case"]]+=1
    return dict(seed=str(seed), family=family, original=old, lost=changed)


if __name__=="__main__":
    seeds = [[11898272431466469989,11414347818072383320,8845189993429512369,5851716543871524113],
             [7719556134493045819,1177552675651836210,14578561083058900491,15503504262414374764]]
    print("ABLATION", json.dumps([inspect(s,i) for i, group in enumerate(seeds,1) for s in group]))
