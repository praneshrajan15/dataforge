"""Replay signed service records independently of worker binaries and the original databases."""
import base64
import io
import json
import re
import sys
import zlib
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from copy import deepcopy
from itertools import product
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from reporting_engine.ports import digest, wire
from reporting_engine.review import explain

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "continuity"))
import reference  # noqa: E402
from audit import audit  # noqa: E402
from populations import make, structure  # noqa: E402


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


def _prefix(packets):
    r = packets["ledger"]
    assert packets["grant"] == r["grant"]
    assert r["pages"] == {str(i): packets[f"source{i}"] for i in range(1, 10)}
    archive, witnessed, reads = [], [], []
    required = {"ledger", "grant", "prefix"} | {f"source{i}" for i in range(1,10)}
    for n, (moves, answers, receipt, seen) in r["history"].items():
        for field, value in [(f"effect{n}", receipt), (f"seen{n}", seen)]:
            assert packets[field] == value
            required.add(field)
        archive.append([int(n), receipt])
        witnessed.append([int(n), seen])
        for k, values in [("move", moves), ("read", answers)]:
            for j, value in enumerate(values, 1):
                tag = f"{k}{n}.{j}"
                assert packets[tag] == value
                required.add(tag)
                if k == "read":
                    reads.append([int(n), j-1, value])
    assert required == packets.keys()
    for key, expected in (("archive", archive), ("observed", witnessed), ("reads", reads)):
        assert sorted(packets["prefix"][key]) == sorted(expected)
    return r


def _mutants(packets):
    for attack in ("missing", "stale", "witness", "first", "reader", "prior", "duplicate", "seed"):
        bad = deepcopy(packets)
        report = bad["ledger"]
        history = report["history"]
        if attack == "missing":
            del history["2"]
        elif attack == "stale":
            report["pages"]["4"] = report["pages"]["3"]
        elif attack == "first":
            bad["move1.1"][1] = {"hold": "conflict"}
        elif attack == "reader":
            history["1"][2]["body"]["readers"].remove("dashboard")
        elif attack == "witness":
            history["8"][3] = history["9"][3]
        elif attack == "prior":
            history["9"][3]["body"]["prior"].clear()
        elif attack == "duplicate":
            bad["prefix"]["archive"].append(bad["prefix"]["archive"][0])
        else:
            report["seed"] += 1
        try:
            with redirect_stdout(io.StringIO()):
                audit(_prefix(bad), make)
        except (AssertionError, InvalidSignature, ValueError, KeyError):
            continue
        raise AssertionError(attack)
    print("MUTANTS rejected 8 corruptions of signed source, attempt and observation history")


def _canonical(data):
    # Ignore names, dates, order, and duplicate naming of the same graph.
    p, u = [r[0] for r in data["parents"]], [r[0] for r in data["units"]]
    from itertools import permutations
    return min(tuple(sorted(tuple(int([a,b] in data["edges"]) for a in order) for b in u))
               for order in permutations(p))


def replay(path, expected_sha, wave):
    draw, records = _read(path)
    assert draw[:2] == [expected_sha, str(wave)]
    print("REPLAY", *draw)
    totals, editions = defaultdict(Counter), defaultdict(Counter)
    commitments, seeds, roots, structures = {}, set(), set(), set()
    expected = set(product(("csv","sql","xlsx","linked"), ("catalog","supplied"),
                           ("cold","prepared"), ("engine","incumbent")))
    for (label, arm), packets in sorted(records.items()):
        if not roots:
            _mutants(packets)
        r = _prefix(packets)
        m, s, k = re.fullmatch(r"compare \((\w+) (\w+) (\w+)\)", label).groups()
        expected.remove((m,s,k,arm))
        assert r["medium"] == m and r["start"] == s and r["prepared"] == (k == "prepared")
        assert r["wave"] == wave and r["seed"] == int(digest([int(draw[2],16), m, s])[:16],16)
        seeds.add(r["seed"])
        root = r["grant"]["body"]["owner"]
        assert root not in roots
        roots.add(root)
        with redirect_stdout(io.StringIO()):
            counts = audit(r, make)
        counts = Counter(counts)
        commitment = counts.pop("commitment")
        assert commitment == commitments.setdefault(label, commitment)
        assert counts["missed"] == counts["regret"] == 0
        for n, (moves, answers, ticket, seen) in r["history"].items():
            x, _ = make(wave, r["seed"], int(n), r["prepared"])
            x["now"] = seen["body"]["at"] - r["pages"][n]["body"]["at"]
            for a in answers:
                reply = a["body"]
                x["answers"][reply["id"]] = reply["reply"]
                x["budget"] -= next(o["cost"] for o in x["menu"] if o["id"] == reply["id"])
            view = explain(digest(r["grant"]), r["grant"], x, moves[-1][1], ticket, seen)
            assert set(view["results"]) == seen["body"]["claims"].keys()
            if n == "7" and arm == "engine" and m=="csv" and s=="catalog" and k=="cold":
                print("OPERATOR", wave, wire(view).decode())
            worlds = moves[-1][1]["worlds"]
            policy = {tuple(w[:4]) for w in worlds}
            row = editions[arm, n]
            row["reads"] += len(answers)
            row["exact_keys"] += sum(d["state"] == "exact" for d in view["results"].values())
            row["changed"] += sum(v == [1] for v in seen["body"]["prior"].values())
            row["unchanged"] += sum(v == [0] for v in seen["body"]["prior"].values())
            row["one_policy"] += int(len(policy) == 1)
            row["all_exact"] += int(all(d["state"] not in ("undefined", "unresolved")
                                        for d in view["results"].values()))
            counts["one_policy" if len(policy)==1 else "multiple_policies"] += 1
            counts["one_world" if len(worlds)==1 else "multiple_worlds"] += 1
            counts["uncertain_prior_late"] += sum(len(v)!=1 or v==[None]
                for v in seen["body"]["prior"].values()) if int(n) in (2,3) else 0
            counts["timely_possible"] += len(x["prior"]) if int(n) not in (2,3) else 0
            counts["exact_decisions_late"] += sum(len(v)==1 and v!=[None]
                for v in seen["body"]["prior"].values()) if int(n) in (2,3) else 0
            if n in ("8", "9"):
                counts["snapshot_exact"] += int(all(d["state"] not in ("undefined", "unresolved")
                                                    for d in view["results"].values()))
            if n == "9":
                before = r["history"]["8"][3]["body"]["claims"]
                counts["stable_refresh"] += sum(v == before[key] for key, v in
                    seen["body"]["claims"].items() if not key.startswith("prior"))
                counts["changed_refresh"] += sum(v != before[key] for key, v in
                    seen["body"]["claims"].items() if not key.startswith("prior"))
            if n == "1":
                structures.add(_canonical(x["live"]))
            if (m,s,k) == ("csv","catalog","cold"):
                print("SAMPLE", wave, arm, n, "worlds",len(worlds), "policies", len(policy),
                      "read", [a["body"]["reply"] for a in answers],
                      "values",wire(seen["body"]["claims"]).decode())
            if n in ("8", "9"):
                assert len(worlds) == 1
        totals[arm,k].update(counts)
    assert not expected and len(seeds) == 8 and len(roots) == 32
    print("INCIDENTS", wave, len(seeds), "initial graph shapes", len(structures), structure(wave))
    for (arm,k), counts in sorted(totals.items()):
        print("AGGREGATE", wave, arm, k, wire(counts).decode())
    for (arm,n), counts in sorted(editions.items()):
        print("EDITION", wave, arm, n, wire(counts).decode())
    return structures


if __name__ == "__main__":
    reference.self_test()
    first, second = (replay(Path(path), sha, i) for i, (path, sha) in
                     enumerate(zip(sys.argv[1::2], sys.argv[2::2], strict=True), 1))
    assert first.isdisjoint(second)
    print("SPLIT disjoint initial incidence graphs")
    print("AUDITED two waves and all first effects")
