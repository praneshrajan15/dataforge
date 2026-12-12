"""Hosted synthetic decision comparison. No customer data or application writes."""

from __future__ import annotations

import json
import os
import random
from collections import Counter
from copy import deepcopy
from pathlib import Path
from time import perf_counter

from dataforge.duplicate_import import decide, parse
from scripts.ci.actual.corpus import sample
from scripts.ci.actual.ordinary import ordinary
from scripts.ci.actual.readback import digest

# Expected decisions are fixed by the histories constructed below. The case name
# and intended outcome never enter the input sent to either procedure.
REPAIR = ("original", "choose-split", "choose-other", "agree")
KEEP = ("single", "distinct")
HOLD = (
    "copy",
    "alias",
    "rename",
    "disagree",
    "unconfirmed",
    "custom-line",
    "unknown-line",
    "stale-choice",
    "protected",
    "no-original",
)


def histories(seed):
    rng = random.Random(seed)
    base = sample()
    base["version"] = "actual_pair_v2"
    split, other = base["rows"]
    other["notes"] = f"Order {rng.randrange(10**8)}"
    start, end = rng.sample(range(100000), 2)
    count = (2, 3, 8, 32)[seed % 4]
    cuts = [0, *sorted(rng.sample(range(1, 3000), count - 1)), 3000]
    split["splits"] = [
        {
            "id": f"c{i}",
            "amount": cuts[i] - cuts[i + 1],
            "category": f"cat{i}",
            "notes": f"line {i}",
        }
        for i in range(count)
    ]
    for key, row, origin in zip((start, end), base["rows"], base["origins"], strict=True):
        row["id"] = origin["row"] = str(key)
        initial = {"id": f"shop-{key}", "name": "Corner Store"}
        origin["initial_payee"] = initial
        row["local_payee"] = initial
        row["inherited_payees"] = {part["id"]: initial for part in row["splits"]}
    choice = {"id": f"chosen-{rng.randrange(10**8)}", "name": "Orchard Market"}
    for name in REPAIR + KEEP + HOLD:
        s = deepcopy(base)
        a, b = s["rows"]
        if name not in ("original", "choose-split", "single", "distinct"):
            b["local_payee"] = b["payee_choice"] = choice
        if name in ("choose-split", "agree"):
            a["local_payee"] = a["payee_choice"] = choice
        if name == "single":
            s["rows"].pop()
            s["origins"].pop()
        elif name == "distinct":
            b["source"]["provider_id"] = s["origins"][1]["source"]["provider_id"] = "booked-2"
        elif name == "copy":
            s["origins"].pop()
        elif name == "alias":
            b["local_payee"] = b["payee_choice"] = dict(choice, name="Corner Store")
        elif name == "rename":
            b["local_payee"] = b["payee_choice"] = dict(choice, id=other["local_payee"]["id"])
        elif name == "disagree":
            a["local_payee"] = a["payee_choice"] = dict(choice, id="different")
        elif name == "unconfirmed":
            del b["payee_choice"]
        elif name == "custom-line":
            a["inherited_payees"]["c0"] = {"id": "independent", "name": "Elsewhere"}
        elif name == "unknown-line":
            a["inherited_payees"].pop(f"c{count - 1}")
        elif name == "stale-choice":
            b["local_payee"] = other["local_payee"]
        elif name == "protected":
            a["protected"] = True
        elif name == "no-original":
            s["origins"][0]["initial_payee"] = None

        expected = ("keep" if name in KEEP else "hold", None)
        if name in REPAIR:
            target = split["local_payee"] if name == "original" else choice
            expected = (
                "repair",
                {
                    "keep": split["id"],
                    "drop": other["id"],
                    "amount": -3000,
                    "category": None,
                    "notes": other["notes"],
                    "splits": split["splits"],
                    "payee": target,
                    "split_payees": {part["id"]: target["id"] for part in split["splits"]},
                },
            )
        rng.shuffle(s["rows"])
        rng.shuffle(s["origins"])
        yield name, json.dumps(s).encode(), expected


def evaluate(method, payload):
    snapshot = parse(payload)
    if method == "ordinary":
        return ordinary(snapshot.model_dump())
    answer = decide(snapshot)
    return answer["decision"], answer["proposal"]


def compare():
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Hosted comparison only")
    cases = [case for seed in range(64) for case in histories(seed)]
    results = {}
    for method in ("ordinary", "dataforge"):
        evaluate(method, cases[0][1])
        start = perf_counter()
        actual = [evaluate(method, payload) for _, payload, _ in cases]
        elapsed = perf_counter() - start
        counts = Counter(unauthorized=0, missed=0, wrong=0, wrong_projection=0)
        errors = Counter()
        for (name, _, goal), answer in zip(cases, actual, strict=True):
            counts[answer[0]] += 1
            if answer != goal:
                errors[name] += 1
                counts["wrong"] += 1
                counts["unauthorized"] += int(answer[0] == "repair" and goal[0] != "repair")
                counts["missed"] += int(answer[0] != "repair" and goal[0] == "repair")
                counts["wrong_projection"] += int(answer[0] == goal[0])
        results[method] = {
            "counts": counts,
            "errors": errors,
            "seconds": elapsed,
            "decisions_sha256": digest(json.loads(json.dumps(actual, sort_keys=True))),
        }
    report = {
        "candidate": os.environ["GITHUB_SHA"],
        "run": os.environ["GITHUB_RUN_ID"],
        "attempt": os.environ["GITHUB_RUN_ATTEMPT"],
        "scope": "Synthetic v2 parsing and decision only. Related variants, no application writes.",
        "seeds": 64,
        "cases": len(cases),
        "input_sha256": digest([p.decode() for _, p, _ in cases]),
        "expected_sha256": digest(
            json.loads(json.dumps([expected for _, _, expected in cases], sort_keys=True))
        ),
        "histories": {"repair": REPAIR, "keep": KEEP, "hold": HOLD},
        "results": results,
    }
    Path("payee-comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results))
    if any(row["errors"] for row in results.values()):
        raise SystemExit("Unexpected payee outcome")


if __name__ == "__main__":
    compare()
