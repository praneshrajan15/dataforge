"""Compare installed, unassisted CSV suggestions against two dirty-only joins.

Usage: python -I blank_challenge.py UNSIGNED_DECIMAL_SEED OUTPUT_JSON
A second interpretation of an identical input reuses exactly the same predictions.
The independent unit for such a pair is one input, not two trials.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

Cell = tuple[int, str]
Row = dict[str, str]
Prediction = tuple[int, str, str, str]


@dataclass(frozen=True)
class _Case:
    family: str
    dirty: bytes
    expected: dict[Cell, str]


def _csv_bytes(rows: list[Row]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


def _read(raw: bytes) -> list[Row]:
    return list(csv.DictReader(io.StringIO(raw.decode(), newline="")))


def _draw(rng: random.Random) -> list[_Case]:
    # Different business rules change both the relevant key and which blanks
    # are legitimate. Derive each answer before destroying the evidence.
    cases = []
    for family in (
        "dispatch",
        "tariff",
        "exceptions",
        "no_donors",
        "identity",
        "decimal",
        "clean",
        "optional",
        "waiver",
    ):
        width = rng.randrange(5, 9)
        periods = rng.randrange(3, 6)
        repeats = rng.randrange(6, 10)
        tags = rng.sample(["oats", "lime", "ash", "bay", "mint", "rye", "fig", "fern"], width)
        lanes = rng.sample(["East", "South", "North", "West", "West Annex"], periods)
        records = []
        missing = set()
        for a, tag in enumerate(tags):
            for b, lane in enumerate(lanes):
                for visit in range(repeats):
                    account = rng.choice(["basic", "trade", "reserve"])
                    if family == "tariff":
                        # No individual key suffices, even for the first period.
                        row = {
                            "origin": tag,
                            "destination": lane,
                            "contract": account,
                            "band": f"T{(a + b) % periods}",
                        }
                        target = "band"
                        drop = visit == 0
                    elif family == "exceptions":
                        # A one-off reroute contradicts otherwise reliable donor groups.
                        row = {
                            "facility": lane,
                            "queue": tag,
                            "service": account,
                            "owner": tags[(a + (visit == 1 and b == 0)) % width],
                        }
                        target = "owner"
                        drop = visit == 0 and b <= 1
                    elif family == "decimal":
                        row = {
                            "grade": tag,
                            "office": lane,
                            "fee": f"{(a + 1) * 11}.25",
                        }
                        target = "fee"
                        drop = visit == b == 0
                    else:
                        row = {
                            "hub": tag,
                            "sector": lane,
                            "plan": account,
                            "route": f"line-{(a + 2) % width}",
                        }
                        target = "route"
                        drop = visit == b == 0
                        if family == "no_donors":
                            drop = a == 0
                        elif family == "identity":
                            target = "ticket"
                        elif family == "clean":
                            drop = False
                        elif family == "waiver":
                            drop = visit == b == a == 0
                    if drop:
                        missing.add(len(records))
                    records.append(row)
        codes = rng.sample(range(1_000_000), len(records))
        hidden = {}
        for i, row in enumerate(records):
            row["ticket"] = f"{codes[i]:08d}"
            if i in missing:
                clean = row[target]
                if family != "optional":
                    hidden[codes[i]] = clean
                row[target] = clean.replace(".", "") if family == "decimal" else ""
        order = list(records[0])
        rng.shuffle(order)
        indices = rng.sample(range(len(records)), len(records))
        raw = _csv_bytes([{key: records[i][key] for key in order} for i in indices])
        expected = {
            (j, target): hidden[codes[i]] for j, i in enumerate(indices) if codes[i] in hidden
        }
        cases.append(_Case(family, raw, expected))
        if family == "waiver":
            cases.append(_Case("waiver_intentional_blank", raw, {}))
    return cases


def _join(raw: bytes, depth: int) -> list[Prediction]:
    # No named targets or clean values. The simple join takes only mutually
    # consistent, repeated local matches. The wider join ranks repeated unanimous
    # groups by leave-one-out precision and support across the observed table.
    rows = _read(raw)
    proposals = []
    for target in rows[0]:
        gaps = [i for i, row in enumerate(rows) if not row[target]]
        if not gaps:
            continue
        alternatives = defaultdict(list)
        keys = sorted(set(rows[0]) - {target})
        for size in range(1, depth + 1):
            for fields in combinations(keys, size):
                groups = defaultdict(Counter)
                for row in rows:
                    key = tuple(row[f] for f in fields)
                    if all(key) and row[target]:
                        groups[key][row[target]] += 1
                correct = 0.0
                total = 0
                for counts in groups.values():
                    n = counts.total()
                    if n > 1:
                        total += n
                        correct += sum(c * (c - 1) for c in counts.values()) / (n - 1)
                if not total:
                    continue
                for i in gaps:
                    key = tuple(rows[i][f] for f in fields)
                    group = groups.get(key)
                    if group and len(group) == 1 and group.total() >= 2:
                        quality = (correct / total, total, group.total(), -size)
                        alternatives[i].append((quality, next(iter(group))))
        for i, choices in alternatives.items():
            best = max(q for q, _ in choices)
            labels = {value for q, value in choices if depth == 1 or q == best}
            if len(labels) == 1:
                proposals.append((i, target, labels.pop(), "update"))
    return proposals


_WORKER = """
import contextlib
import json
import sys
from pathlib import Path
from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline

def cells(fixes):
    return [[f.row, f.column, f.new_value, f.operation] for f in fixes]

for source in sys.argv[1:]:
    path = Path(source)
    with contextlib.redirect_stdout(sys.stderr):
        result = run_repair_pipeline(RepairPipelineRequest(source_path=path, mode="apply"))
    r = result.receipt
    observed = dict(
        source_sha256=r.source_sha256, applied=r.applied, reason=r.reason,
        safety=r.safety_verdict, verifier=r.verifier_verdict, failures=r.failure_reasons,
        issues=r.issues_count, fixes=r.fixes_count, transaction=bool(result.transaction),
        suggested=cells(r.suggested_fixes), candidates=cells(r.candidate_repairs),
        verified=cells(result.fixes), applied_fixes=cells(r.applied_fixes),
    )
    print(json.dumps(observed), flush=True)
"""


def _observe(inputs: list[bytes], base: Path) -> list[dict]:
    paths = []
    for index, raw in enumerate(inputs):
        path = base / str(index) / "table.csv"
        path.parent.mkdir()
        path.write_bytes(raw)
        paths.append(path)
    run = subprocess.run(
        [sys.executable, "-I", "-c", _WORKER, *map(str, paths)],
        cwd=base,
        env={"PATH": os.defpath, "HOME": str(base), "LANG": "C.UTF-8"},
        check=True,
        stdout=subprocess.PIPE,
        timeout=75,
    )
    receipts = [json.loads(line) for line in run.stdout.splitlines()]
    for path, raw, receipt in zip(paths, inputs, receipts, strict=True):
        after = path.read_bytes() if path.is_file() else b""
        receipt["bytes_changed"] = after != raw
        receipt["after_sha256"] = hashlib.sha256(after).hexdigest()
        if after != raw:
            receipt["before_csv"] = raw.decode()
            receipt["after_hex"] = after.hex()
    return receipts


def _score(case: _Case, predictions: list[Prediction]) -> dict[str, int]:
    rows = _read(case.dirty)
    answers = defaultdict(set)
    for i, column, value, operation in predictions:
        answers[i, column].add((value, operation))
    correct = wrong_clean = conflicts = no_change = invalid = 0
    for cell, choices in answers.items():
        i, column = cell
        if i < 0 or i >= len(rows) or column not in rows[i]:
            invalid += 1
            continue
        if len(choices) > 1:
            conflicts += 1
        if cell in case.expected and choices == {(case.expected[cell], "update")}:
            correct += 1
        elif choices == {(rows[i][column], "update")}:
            no_change += 1
        elif cell not in case.expected:
            wrong_clean += 1
    return {
        "true": correct,
        "false": len(answers) - correct,
        "missed": len(case.expected) - correct,
        "clean_at_risk": wrong_clean,
        "conflicting": conflicts,
        "invalid": invalid,
        "no_change": no_change,
        "raw_predictions": len(predictions),
    }


def _changes(raw: bytes, receipt: dict) -> list[Prediction]:
    if not receipt["bytes_changed"]:
        return []
    before = _read(raw)
    after = _read(bytes.fromhex(receipt["after_hex"]))
    result = []
    for i, row in enumerate(before):
        for key, value in row.items():
            if i >= len(after) or key not in after[i]:
                result.append((i, key, "", "removed"))
            elif after[i][key] != value:
                result.append((i, key, after[i][key], "update"))
    return result


def _main(seed: int, destination: Path, draw=_draw, script=Path(__file__)) -> None:
    if not 0 <= seed < 2**64:
        raise ValueError("Expected an unsigned 64-bit seed")
    rng = random.Random(seed)
    cases = [case for _ in range(3) for case in draw(rng)]
    inputs = list(dict.fromkeys(case.dirty for case in cases))
    rng.shuffle(inputs)
    predictions = {raw: {"single_key": _join(raw, 1), "composite": _join(raw, 2)} for raw in inputs}
    with tempfile.TemporaryDirectory() as directory:
        receipts = _observe(inputs, Path(directory))
    records = {}
    failures = []
    for raw, receipt in zip(inputs, receipts, strict=True):
        digest = hashlib.sha256(raw).hexdigest()
        if receipt["source_sha256"] != digest:
            failures.append(f"input mismatch {digest}")
        if receipt["bytes_changed"] or receipt["applied"] or receipt["applied_fixes"]:
            failures.append(f"unexpected write {digest}")
        predictions[raw].update(
            suggested=receipt["suggested"],
            candidates=receipt["candidates"],
            verified=receipt["verified"],
            writes=_changes(raw, receipt),
        )
        records[digest] = {
            "rows": len(_read(raw)),
            "receipt": receipt,
            "single_key": predictions[raw]["single_key"],
            "composite": predictions[raw]["composite"],
        }
    totals = defaultdict(lambda: defaultdict(Counter))
    observations = []
    for case in cases:
        digest = hashlib.sha256(case.dirty).hexdigest()
        scores = {}
        for name, edits in predictions[case.dirty].items():
            scores[name] = _score(case, edits)
            totals[case.family][name].update(scores[name])
            if scores[name]["invalid"]:
                failures.append(f"invalid {name} coordinate {digest}")
        observations.append(
            {
                "family": case.family,
                "input_sha256": digest,
                "expected": [[i, col, v] for (i, col), v in case.expected.items()],
                "scores": scores,
            }
        )
    if len(inputs) != 27 or not totals["dispatch"]["single_key"]["true"]:
        failures.append("missing independent inputs or ineffective positive control")
    if not totals["tariff"]["composite"]["true"]:
        failures.append("ineffective composite control")
    report = {
        "seed": str(seed),
        "python": sys.version,
        "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
        "scorer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "inputs": records,
        "observations": observations,
        "families": totals,
        "failures": failures,
    }
    destination.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print("family,arm,true,false,missed,clean_at_risk,raw_predictions")
    for family, arms in totals.items():
        for name, score in arms.items():
            print(
                family,
                name,
                score["true"],
                score["false"],
                score["missed"],
                score["clean_at_risk"],
                score["raw_predictions"],
                sep=",",
            )
    if failures:
        raise SystemExit("\n".join(failures))


if __name__ == "__main__":
    _main(int(sys.argv[1]), Path(sys.argv[2]))
