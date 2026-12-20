"""Blind CSV check of decimal suggestions on synthetic film digitization bills."""

import csv
import json
import random
from decimal import Decimal, InvalidOperation

from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline


def test_numeric_roles_on_archive_bills(tmp_path):
    rng = random.Random(746031)
    results = {}
    for name, shift, long_reels in (
        ("ordinary", 10, 0),
        ("festival", 1, 3),
        ("mixed", 100, 2),
    ):
        rows = []
        count = rng.randrange(64, 81)
        codes = rng.sample(range(40001, 48000), count)
        for i, code in enumerate(codes):
            # A long reel costs proportionally more. An older vault also has
            # longer numeric identifiers, unrelated to duration or charges.
            duration = rng.randint(31, 43) * (10 if i < long_reels else 1)
            rate = Decimal(rng.randint(146, 179)).scaleb(-2)
            total = rate * duration
            category = "long" if i < long_reels else "regular"
            if i == count - 2 and long_reels:
                code *= 10
                category = "code"
            truth = str(total)
            if i == count - 1 and shift != 1:
                total *= shift
                category = "shift"
            values = [f"R{code}", code, duration, str(rate), str(total)]
            rows.append((values, truth, category))
        rng.shuffle(rows)
        path = tmp_path / f"{name}.csv"
        fields = ["reel", "vault_code", "minutes", "unit_price", "charge"]
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(fields)
            writer.writerows(values for values, _, _ in rows)
        before = path.read_bytes()
        response = run_repair_pipeline(
            RepairPipelineRequest(source_path=path, mode="apply", schema=None)
        )
        findings = {"correct": 0, "long": 0, "code": 0, "other": 0}
        for fix in response.receipt.suggested_fixes:
            _, truth, category = rows[fix.row]
            if category == "shift" and fix.column == "charge":
                try:
                    if Decimal(str(fix.new_value)) == Decimal(truth):
                        findings["correct"] = 1
                        continue
                except InvalidOperation:
                    pass
            if fix.column == "vault_code":
                findings["code"] += 1
            elif category == "long":
                findings["long"] += 1
            else:
                findings["other"] += 1
        results[name] = {
            **findings,
            "eligible": int(shift != 1),
            "applied": bool(response.receipt.applied),
            "changed": path.read_bytes() != before,
        }
    print(json.dumps(results, sort_keys=True))
    assert all(not r["applied"] and not r["changed"] for r in results.values()), results
    assert all(r["correct"] == r["eligible"] for r in results.values()), results
    assert all(r["code"] == r["long"] == r["other"] == 0 for r in results.values()), results


def test_exact_decimal_spelling_and_unit_conversion_survive_review(tmp_path):
    path = tmp_path / "amounts.csv"
    amounts = ["6.11", "5.99", "6.21", "6.20", "6.01"] * 10
    amounts.extend(["620.00", "62.12000000000001"])
    raw = ("amount\n" + "\n".join(amounts) + "\n").encode()
    path.write_bytes(raw)
    result = run_repair_pipeline(RepairPipelineRequest(source_path=path, mode="apply"))
    assert sorted((f.row, f.new_value) for f in result.receipt.suggested_fixes) == [
        (50, "6.20"),
        (51, "6.212000000000001"),
    ]
    assert path.read_bytes() == raw

    # Unequal factors, exact change of units and two similar extremes.
    # The first satisfies the conversion. The second breaks it.
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("x", "y", "z"))
        for i in range(80):
            x = (5000 + i) * (10 if i == 0 else 1)
            y = 41 + i % 7
            writer.writerow((x, y, Decimal(x * y).scaleb(-3) * (10 if i == 1 else 1)))
    before = path.read_bytes()
    result = run_repair_pipeline(RepairPipelineRequest(source_path=path, mode="apply"))
    assert [(s.row, s.column) for s in result.receipt.suggested_fixes] == [(1, "z")]
    assert path.read_bytes() == before
