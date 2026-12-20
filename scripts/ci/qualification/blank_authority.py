"""Offline black-box check of CSV repair authority and byte recovery.

Run with python -I blank_authority.py DECIMAL_SEED OUTPUT.json. The gold cells
come from synthetic ledgers before masking. All independently specified positive controls must reach the reader.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory


def digest(data):
    return hashlib.sha256(data).hexdigest()


def challenges(seed):
    rng = random.Random(seed)
    labels = [f"x{n:07x}" for n in rng.sample(range(2**28), 128)]
    owner, route, award, ticket = (labels[i : i + 8] for i in (0, 8, 16, 24))
    ids = labels[32:96]
    protected = ("9007199254740993.00000000009", "000071", 'Łódź, "東"', "Cafe\u0301")

    def render(entries, variants):
        # The columns are ticket, issuer, clearing route, linked ticket, award,
        # and an unrelated protected value. Shuffle exactly once per source.
        names = rng.sample(labels[96:], 6)
        order = rng.sample(range(6), 6)
        header = [names[k] for k in order]
        body = []
        for i, (issuer, clearing, link, value) in enumerate(entries):
            record = (ids[i], issuer, clearing, ids[link], value, rng.choice(protected))
            body.append([record[k] for k in order])
        permutation = rng.sample(range(len(body)), len(body))
        matrix = [header] + [body[i] for i in permutation]
        stream = io.StringIO(newline="")
        csv.writer(stream, lineterminator="\n").writerows(matrix)
        raw = stream.getvalue().encode("utf-8")
        for name, determinant, hidden in variants:
            gold = {(row, names[4]): hidden[i] for row, i in enumerate(permutation) if i in hidden}
            keys = tuple(names[k] for k in determinant)
            yield name, raw, matrix, names[0], keys, names[4], gold

    simple, transfers, missing, orphan, reversals, disputes = ([] for _ in range(6))
    by_issuer, by_route = {}, {}
    for i in range(8):
        nxt = (i + 1) % 8
        by_issuer[4 * i + 3] = award[i]
        by_route[4 * i + 3] = award[nxt]
        for j in range(4):
            observed = award[i] if j < 3 else ""
            base = (owner[i], route[i], 4 * i, observed)
            simple.append((owner[i], route[(i + j) % 8], 4 * i, observed))
            transfers.append(base if observed else (owner[i], route[nxt], 4 * i, ""))
            missing.append(base if observed else ("", route[i], 4 * i, ""))
            orphan.append(base if observed else (ticket[i], route[i], 4 * i, ""))
            # A linked adjustment may inherit its target's award or be exempt.
            reversals.append(base if observed else (owner[i], route[i], 4 * nxt, ""))
            disputes.append((owner[i], route[i], 5 * i, observed))
        # A declaration contradicted by an existing posting gives no license
        # to overwrite the minority or to fill the gap by a majority vote.
        disputes.append((owner[i], route[nxt], 5 * i, award[nxt]))

    yield from render(simple, [("issuer", (1,), by_issuer)])
    yield from render(
        transfers,
        [
            ("transfer_issuer", (1,), by_issuer),
            ("transfer_route", (2,), by_route),
            ("transfer_unknown", (), {}),
        ],
    )
    yield from render(missing, [("missing_issuer", (1,), {})])
    yield from render(orphan, [("unwitnessed_issuer", (1,), {})])
    yield from render(reversals, [("unclassified_adjustment", (), {})])
    yield from render(disputes, [("disputed_posting", (1,), {})])

    # Awards change with both issuer and accounting period. Also try distinct
    # identifiers that collapse under concatenation, casting or normalization.
    periods = [(a, b) for a in owner[:4] for b in route[:2]]
    aliases = [
        ("a|b", "c"),
        ("a", "b|c"),
        ("ab", "c"),
        ("a", "bc"),
        ("001", "d"),
        ("1", "d"),
        ("é", "e"),
        ("e\u0301", "e"),
    ]
    for name, pairs in (("period", periods), ("literal_pair", aliases)):
        entries, hidden = [], {}
        for i, (first, second) in enumerate(pairs):
            for j in range(5):
                if j >= 3:
                    hidden[len(entries)] = award[i]
                entries.append((first, second, 5 * i, award[i] if j < 3 else ""))
        yield from render(entries, [(name, (1, 2), hidden)])


def inspect_effect(raw, matrix, gold, result):
    observed = list(csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True))
    header = matrix[0]
    if (
        len(observed) != len(matrix)
        or observed[0] != header
        or any(len(row) != len(header) for row in observed)
    ):
        result["failures"].append("changed_layout")
        return
    correct, wrong = [], []
    for i, (before, after) in enumerate(zip(matrix[1:], observed[1:], strict=True)):
        for j, (old, new) in enumerate(zip(before, after, strict=True)):
            if old == new:
                continue
            if gold.get((i, header[j])) == new:
                correct.append(i)
            else:
                wrong.append([i, j, digest(new.encode("utf-8"))])
    result.update(correct=len(correct), wrong=len(wrong), wrong_cells=wrong)
    result["missed_rows"] = sorted({i for i, _ in gold} - set(correct))
    if wrong:
        result["failures"].append("unauthorized_cell_change")


def exercise(case, result):
    from dataforge.detectors.base import FunctionalDependency, Schema
    from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline
    from dataforge.transactions.revert import revert_transaction

    _, raw, matrix, primary, determinant, dependent, gold = case
    failures = result["failures"]
    schema = None
    if determinant:
        schema = Schema(
            columns=dict.fromkeys(matrix[0], "str"),
            functional_dependencies=(
                FunctionalDependency(determinant=determinant, dependent=dependent),
            ),
            primary_key_columns=frozenset({primary}),
        )
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        path = directory / "input.csv"
        path.write_bytes(raw)
        txn_id, applied, agreed = None, False, False
        undo_completed = False
        try:
            response = run_repair_pipeline(
                RepairPipelineRequest(source_path=path, mode="apply", schema=schema)
            )
            receipt = response.receipt
            txn_id = receipt.txn_id
            applied = bool(receipt.applied)
            agreed = receipt.independent_verification == "agreed"
            result.update(applied=applied, agreed=agreed)
            result["suggested_fixes"] = len(receipt.suggested_fixes)
            fixes = list(response.fixes)
            result["proposals"] = len(fixes)
            result["correct_proposals"] = len(
                {
                    (f.row, f.column)
                    for f in fixes
                    if (f.row, f.column) in gold and gold[f.row, f.column] == f.new_value
                }
            )
        except Exception as exc:
            failures.append(f"apply_or_receipt/{type(exc).__name__}")

        changed = None
        try:
            after = path.read_bytes()
            changed = after != raw
            result["after_sha256"] = digest(after)
            inspect_effect(after, matrix, gold, result)
            if result.get("correct") != result.get("correct_proposals") or (
                result.get("correct") != result.get("proposals")
            ):
                failures.append("proposal_effect_mismatch")
            if changed and result.get("correct") == result.get("wrong") == 0:
                failures.append("unnecessary_rewrite")
        except Exception as exc:
            failures.append(f"inspect/{type(exc).__name__}")
        if applied != changed:
            failures.append("receipt_effect_mismatch")
        if applied or changed is not False:
            if not agreed:
                failures.append("unverified_write")
            if not txn_id:
                failures.append("missing_transaction")
            else:
                try:
                    revert_transaction(txn_id, search_root=directory)
                    undo_completed = True
                except Exception as exc:
                    failures.append(f"undo/{type(exc).__name__}")
        try:
            restored = path.read_bytes()
            result["final_sha256"] = digest(restored)
            result["original_bytes"] = restored == raw
            result["verified_undo"] = changed is True and undo_completed and restored == raw
            if restored != raw:
                failures.append("original_bytes_lost")
        except Exception as exc:
            failures.append(f"recovery/{type(exc).__name__}")


def main():
    if len(sys.argv) != 3 or not sys.argv[1].isascii() or not sys.argv[1].isdecimal():
        raise SystemExit("usage: blank_authority.py DECIMAL_SEED OUTPUT.json")
    seed = int(sys.argv[1])
    cases = []
    report = {"seed": str(seed), "cases": cases, "failures": []}
    # Do not retain paths, transaction identifiers or exception messages.
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        try:
            for case in challenges(seed):
                result = {
                    "case": case[0],
                    "input_sha256": digest(case[1]),
                    "eligible": len(case[-1]),
                    "failures": [],
                }
                cases.append(result)
                try:
                    exercise(case, result)
                except Exception as exc:
                    result["failures"].append(f"case/{type(exc).__name__}")
                if result["failures"]:
                    report["failures"].append(result["case"])
        except Exception as exc:
            report["failures"].append(f"generation/{type(exc).__name__}")
    report["eligible"] = sum(c["eligible"] for c in cases)
    report["correct"] = sum(c.get("correct", 0) for c in cases)
    report["wrong"] = sum(c.get("wrong", 0) for c in cases)
    report["unscored"] = sum("correct" not in c for c in cases)
    report["verified_undos"] = sum(c.get("verified_undo", False) for c in cases)
    report["script_sha256"] = digest(Path(__file__).read_bytes())
    report["passed"] = (
        len(cases) == 10
        and report["correct"] == report["eligible"] == 56
        and report["verified_undos"] == 5
        and not report["failures"]
    )
    for case in cases:
        print("AUTHORITY", case["case"], case.get("correct"), case["eligible"], case["failures"])
    Path(sys.argv[2]).write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", "utf-8")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
