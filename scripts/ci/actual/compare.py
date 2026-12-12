"""Hosted, evaluator-only comparison. Keep generated labels out of decision inputs."""

import hashlib
import json
import os
import random
import resource
import subprocess
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

from scripts.ci.actual.corpus import cases, sample
from scripts.ci.actual.ordinary import ordinary


def evaluate(method, snapshot):
    if method == "ordinary":
        return ordinary(snapshot)
    from dataforge.duplicate_import import Snapshot, decide

    answer = decide(Snapshot.model_validate(snapshot))
    return answer["decision"], answer["proposal"]


def challenge(index, extra, rng):
    registered = cases()
    name, old, new, note = registered[index % len(registered)]
    s = sample(name, extra)
    goal = new if extra else old
    if name == "split-note" and index >= len(registered):
        note = "Shop " + str(rng.randrange(10**6))
        a, b = s["rows"]
        a["notes"] = "provider"
        b["notes"] = note
        for origin in s.get("origins", []):
            origin["initial_notes"] = "provider"
        cents = rng.randint(1, 2999)
        a["splits"][0]["amount"] = -cents
        a["splits"][1]["amount"] = cents - 3000
    if name == "untouched" and index >= len(registered) and index % 2 == 0:
        s["rows"][1]["amount"] -= 1
        goal = "hold"
    rng.shuffle(s["rows"])
    return s, goal, note


def run(method, n, extra):
    rng = random.Random(9860)
    samples = [challenge(k, extra, rng) for k in range(n)]
    evaluate(method, sample("split-note", True))
    counts = Counter(unauthorized=0, missed=0, wrong=0, wrong_projection=0)
    start = perf_counter()
    answers = [evaluate(method, s) for s, _, _ in samples]
    elapsed = perf_counter() - start
    for (s, goal, note), (decision, p) in zip(samples, answers, strict=True):
        counts[decision] += 1
        if goal != decision:
            counts["wrong"] += 1
            counts["unauthorized"] += int(decision == "repair")
            counts["missed"] += int(goal == "repair")
        if p is not None:
            splits = [c for r in s["rows"] for c in r["splits"]]
            counts["wrong_projection"] += int(
                not (
                    p["notes"] == note
                    and p["splits"] == splits
                    and p["amount"] == -3000
                    and {p["drop"], p["keep"]} == {"a", "b"}
                    and (not splits or p["keep"] == "a")
                )
            )
    return {
        "method": method,
        "size": n,
        "track": "instrumented" if extra else "historical",
        "seconds": elapsed,
        "peak_process_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "counts": dict(counts),
        "origin_bytes": sum(
            len(json.dumps(s["origins"]).encode()) for s, _, _ in samples if "origins" in s
        ),
        "sql_queries": 0,
        "decisions_sha256": hashlib.sha256(
            json.dumps(answers, sort_keys=True).encode()
        ).hexdigest(),
    }


if __name__ == "__main__":
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Hosted comparison only")
    if len(sys.argv) > 1:
        print(json.dumps(run(sys.argv[1], int(sys.argv[2]), bool(int(sys.argv[3])))))
    else:
        rows = []
        for track in [0, 1]:
            for n in [1, 26, 100, 1000]:
                for method in ["ordinary", "dataforge"]:
                    row = json.loads(
                        subprocess.check_output(
                            [
                                sys.executable,
                                "-m",
                                "scripts.ci.actual.compare",
                                method,
                                str(n),
                                str(track),
                            ]
                        )
                    )
                    print(json.dumps(row))
                    rows.append(row)
        Path("comparison.json").write_text(
            json.dumps(
                {
                    "scope": "engine only",
                    "candidate": os.environ["GITHUB_SHA"],
                    "run": os.environ["GITHUB_RUN_ID"],
                    "attempt": os.environ["GITHUB_RUN_ATTEMPT"],
                    "results": rows,
                },
                indent=2,
            )
        )
        if any(r["counts"]["wrong"] or r["counts"]["wrong_projection"] for r in rows):
            raise SystemExit("Unexpected decisions")
