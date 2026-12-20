"""Score suggestions against synthetic coating measurements held before masking."""

import csv
import hashlib
import io
import json
import random
import sys
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory


def sheets(seed):
    rng = random.Random(seed)
    for name, scale, mask, factor in (
        ("consumption", 1, "grams", 10),
        ("dosage", 1, "grams_per_m2", 100),
        ("conversion", 10000, "cm2", 10),
        ("variable_finish", 1, None, 1),
        ("numbering", 1, None, 1),
    ):
        area = "m2" if scale == 1 else "cm2"
        records = []
        codes = rng.sample(range(12000, 19000), rng.randint(76, 98))
        sizes = rng.sample(range(210, 481), len(codes))
        for i, code in enumerate(codes):
            surface = Decimal(sizes[i]).scaleb(-2)
            dose = Decimal(rng.randint(121, 183))
            if i in (1, 2):
                surface *= 10  # Large panels consume proportionally more coating.
            if name == "variable_finish" and i == 0:
                dose *= 10  # Legitimate multilayer finish with no recorded rate.
            if name == "numbering":
                # The original panels were numbered by size, the replacement
                # carries a longer catalog code. Neither is a measurement.
                code = int(surface * 100) * (100 if i else 1000)
            record = {
                "sample": f"S{i:04d}",
                "panel_code": code,
                area: surface * scale,
                "grams_per_m2": dose,
                "grams": surface * dose,
            }
            if name == "variable_finish":
                del record["grams_per_m2"]
            truth = {}
            if i == 0 and mask:
                truth[mask] = record[mask]
                record[mask] *= factor
            records.append((record, truth))
        rng.shuffle(records)
        fields = list(records[0][0])
        rng.shuffle(fields)
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(record for record, _ in records)
        gold = {(i, key): v for i, (_, truth) in enumerate(records) for key, v in truth.items()}
        yield name, stream.getvalue().encode("utf-8"), gold


def score(raw, gold, result):
    from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline

    with TemporaryDirectory() as directory:
        path = Path(directory) / "panels.csv"
        path.write_bytes(raw)
        try:
            response = run_repair_pipeline(
                RepairPipelineRequest(source_path=path, mode="apply", schema=None)
            )
        finally:
            result["changed"] = not path.is_file() or path.read_bytes() != raw
        result["applied"] = bool(response.receipt.applied)
        hits, errors = set(), Counter()
        for fix in response.receipt.suggested_fixes:
            key = (fix.row, fix.column)
            try:
                if key in gold and Decimal(str(fix.new_value)) == gold[key]:
                    hits.add(key)
                    continue
            except InvalidOperation:
                pass
            errors[str(fix.column)] += 1
        result.update(
            correct=len(hits),
            missed=len(gold) - len(hits),
            wrong=sum(errors.values()),
            wrong_by_column=dict(errors),
        )


def main(seed, output):
    cases = {}
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        for name, raw, gold in sheets(seed):
            result = {"eligible": len(gold), "sha256": hashlib.sha256(raw).hexdigest()}
            cases[name] = result
            try:
                score(raw, gold, result)
            except Exception as exc:
                result["error"] = type(exc).__name__
    passed = all("error" not in c and not c["changed"] and not c["applied"] for c in cases.values())
    report = {"seed": str(seed), "cases": cases, "passed": passed}
    for metric in ("eligible", "correct", "missed", "wrong"):
        report[metric] = sum(c.get(metric, 0) for c in cases.values())
    Path(output).write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", "utf-8")
    print("NUMERIC", report["correct"], report["missed"], report["wrong"])
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), sys.argv[2]))
