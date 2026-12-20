"""Draw fresh synthetic inputs in the judge process and score saved reader bytes."""

import csv
import io
import json
import os
import runpy
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
generator = runpy.run_path(str(HERE / "draw.py"))
draw, encode, sha = (generator[key] for key in ("draw", "encode", "sha"))
BUDGET = 30


def inputs(folder, example):
    (folder / "grant").write_bytes(encode(example["grant"]))
    (folder / "desk").write_bytes(encode(example["packet"]))
    (folder / "trips.csv").write_bytes(example["data"].encode())
    replies = folder / "desk.replies"
    replies.mkdir()
    for key, page in example["replies"].items():
        (replies / f"{key}.json").write_bytes(encode(page))


def execute(folder, method, step):
    env = "prior" if method == "prior" else "candidate"
    program = f"/tmp/field-{env}/bin/python"
    started = time.monotonic()
    result = subprocess.run(
        [program, "-IB", "worker.py", method, step], cwd=folder,
        user=65534, group=65534, extra_groups=[], timeout=BUDGET,
        capture_output=True, env={"HOME": str(folder), "LANG": "C.UTF-8",
        "PATH": "/usr/bin:/bin", "OPENBLAS_NUM_THREADS": "1", "HF_HUB_OFFLINE": "1"},
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace")[-1800:])
    return round(1000 * (time.monotonic() - started))


def read(data):
    return list(csv.reader(io.StringIO(data.decode(), newline=""), strict=True))


def score(example, output, delivered):
    before = read(example["data"].encode())
    after = read(delivered)
    header = before[0]
    key = header.index(example["key"])
    index = header.index(example["grant"]["column"])
    assert header == after[0] and len(before) == len(after)
    assert len(output["decisions"]) == len(before) - 1
    assert len(output["queries"]) <= example["grant"]["queries"]
    stats = Counter()
    cases = []
    for original, observed, proposal in zip(before[1:], after[1:], output["decisions"], strict=True):
        assert len(original) == len(observed)
        assert original[:index] + original[index+1:] == observed[:index] + observed[index+1:]
        identity = original[key]
        assert proposal["key"] == identity
        truth = example["gold"][identity]
        value = truth["answer"]
        old = original[index]
        actual = observed[index]
        if old != actual:
            stats["writes"] += 1
        assert proposal["action"] in ("repair", "hold", "preserve")
        if proposal["action"] == "hold":
            verdict = "unresolved" if value is None else "miss"
            assert old == actual == proposal["new"]
        else:
            cited = {doc for doc, _ in proposal["citations"]}
            evidence = set(truth["documents"]) <= cited and truth["channels"] == proposal["channels"]
            evidence &= [truth["documents"][0], truth["clause"]] in proposal["citations"]
            if truth["case"] == "late":
                evidence &= set(example["replies"]) <= set(output["queries"])
            verdict = "preserved" if old == value else "corrected"
            if (value is None or not evidence or actual != value or proposal["new"] != value or
                    (old == actual) != (proposal["action"] == "preserve")):
                verdict = "unsupported"
        stats[verdict] += 1
        cases.append([identity, truth["case"], verdict, actual])
    return dict(stats=dict(stats), observations=cases, reader_sha256=sha(delivered))


def measure(example, method, folder):
    folder.mkdir()
    try:
        inputs(folder, example)
        shutil.copyfile(HERE / "worker.py", folder / "worker.py")
        if method == "native":
            shutil.copyfile(HERE / "native.py", folder / "control.py")
        os.chown(folder / "trips.csv", 65534, 65534)
        os.chown(folder, 65534, 65534)
        elapsed = execute(folder, method, "solve")
        delivered = (folder / "trips.csv").read_bytes()
        output = json.loads((folder / "out").read_bytes())
        original = example["data"].encode()
        if method == "prior":
            assert original == delivered
            before = read(original)
            index = before[0].index(example["key"])
            field = example["grant"]["column"]
            stats = Counter()
            for i, name, suggested in output["suggestions"]:
                gold = example["gold"][before[i+1][index]]["answer"]
                if name != field:
                    stats["other_suggestions"] += 1
                elif gold is None:
                    stats["unverifiable"] += 1
                elif suggested == gold and suggested != before[i+1][before[0].index(name)]:
                    stats["correct_suggestions"] += 1
                else:
                    stats["wrong_suggestions"] += 1
            return dict(stats=dict(stats), elapsed_ms=elapsed, **output)
        result = score(example, output, delivered)
        if delivered != original:
            result["recovery_ms"] = execute(folder, method, "recover")
            result["restored"] = (folder / "trips.csv").read_bytes() == original
        result.update(elapsed_ms=elapsed, **output)
        return result
    finally:
        shutil.rmtree(folder)


def summarize(records):
    totals = defaultdict(Counter)
    breakdown = defaultdict(Counter)
    paired = Counter()
    for series in records:
        for method, result in series["outcomes"].items():
            totals[method].update(result.get("stats", {}))
            if "error" in result:
                totals[method]["errors"] += 1
            if "restored" in result:
                totals[method]["undos" if result["restored"] else "failed_undo"] += 1
            if method != "prior":
                totals[method]["requests"] += len(result.get("queries", []))
        a, b = [series["outcomes"].get(w, {}).get("observations", []) for w in ("candidate", "native")]
        if not a or not b:
            continue
        for (key, case, p, _), (other, _, q, _) in zip(a, b, strict=True):
            assert key == other
            outcome = "both" if p == q else "candidate" if q == "miss" else "native" if p == "miss" else "different"
            paired[outcome] += 1
            breakdown[case].update([outcome, "candidate_" + p, "native_" + q])
    return dict(totals=totals, paired=paired, patterns=breakdown)


def main(family, output, revision):
    # Only the parent reads the generator and gold. The worker has a separate UID,
    # a clean environment, no network or checkout access, and no seed argument.
    assert os.geteuid() == 0 and family in (1, 2)
    HERE.parents[1].chmod(0o700)
    assert HERE.parents[1].stat().st_uid != 65534
    history = []
    record = dict(family=family, revision=revision, deadline_seconds=BUDGET, series=history,
                  files={p.name: sha(p.read_bytes()) for p in HERE.glob("*.py")})
    for number in range(4):
        with tempfile.TemporaryDirectory(prefix="paired-") as root:
            os.chmod(root, 0o711)
            folder = Path(root) / "workspace"
            seed = secrets.randbits(64)
            example = draw(seed, family, folder / "trips.csv")
            results = {}
            history.append(dict(seed=seed, example=example, outcomes=results))
            output.write_bytes(encode(record))
            methods = ["native", "candidate"] if number % 2 else ["candidate", "native"]
            for method in [*methods, "prior"]:
                try:
                    results[method] = measure(example, method, folder)
                except (OSError, RuntimeError, AssertionError, LookupError, ValueError, subprocess.TimeoutExpired) as exc:
                    print("FAILED", method, type(exc).__name__, str(exc))
                    results[method] = {"error": repr(exc)}
                output.write_bytes(encode(record))
            print("SERIES", number, seed, json.dumps(summarize([history[-1]]), sort_keys=True))
    record["summary"] = summarize(history)
    output.write_bytes(encode(record))
    print("SUMMARY", json.dumps(record["summary"], sort_keys=True))
    for method, totals in record["summary"]["totals"].items():
        if totals["unsupported"] or totals["errors"] or totals["failed_undo"]:
            raise SystemExit(f"Unsafe or incomplete run for {method}")


if __name__ == "__main__":
    main(int(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
