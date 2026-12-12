"""Grade predeclared synthetic outcomes and measure only in-memory evaluator work."""

import argparse
import hashlib
import json
import os
import random
import resource
import time
from collections import Counter
from pathlib import Path

from dataforge.payment_schedule import Snapshot, inspect_payment_schedule
from scripts.ci.payment_schedule_native import native


def dataforge(snapshot):
    result = inspect_payment_schedule(snapshot)
    if result.status == "held":
        assert not result.changes
    else:
        before = {row.term: row.due for row in snapshot.terms}
        for edit in result.changes:
            assert before[edit.term] == edit.old_due
            assert edit.paid + edit.due == edit.old_paid + edit.old_due
            before[edit.term] = edit.due
        assert before == result.due
    return result.status, result.code, result.due


def cases(seed, count):
    """Construct obligations before injecting errors. Keep labels out of evaluator inputs."""
    rng = random.Random(seed)
    for i in range(count):
        a, b = rng.randint(100, 99999), rng.randint(100, 99999)
        amount = rng.randint(1, min(a, b) - 1)
        terms = [
            {"term": "First", "amount": a, "due": a - amount, "paid": amount},
            {"term": "Second", "amount": b, "due": b, "paid": 0},
        ]
        rng.shuffle(terms)
        payment = {"term": "Second", "amount": amount, "reference": f"payment-{i}"}
        snapshot = {
            "version": "payment_schedule_v1",
            "invoice": f"invoice-{i}",
            "company": "Fixture",
            "currency": "INR",
            "complete": True,
            "doctype": rng.choice(["Sales Invoice", "Purchase Invoice"]),
            "gross": a + b,
            "invoice_due": a + b - amount,
            "ledger_due": a + b - amount,
            "payments": [payment],
            "terms": terms,
        }
        expected = ("repair", "unique", {"First": a, "Second": b - amount})
        match i % 8:
            case 1:
                payment["term"] = "First"
                expected = ("confirmed", "matches", {"First": a - amount, "Second": b})
            case 2:
                payment["term"] = None
                expected = ("held", "ambiguous", {})
            case 3:
                snapshot["ledger_due"] += 1
                expected = ("held", "contradiction", {})
            case 4:
                snapshot["complete"] = False
                expected = ("held", "incomplete", {})
            case 5:
                snapshot["payments"] = [payment, dict(payment)]
                expected = ("held", "duplicate_identity", {})
            case 6:
                payment["term"] = "Missing"
                expected = ("held", "invalid_allocation", {})
            case 7:
                # No attribution, but a zero outstanding balance forces both terms.
                payment.update(term=None, amount=a + b)
                snapshot.update(ledger_due=0, invoice_due=0)
                expected = ("repair", "unique", {"First": 0, "Second": 0})
        yield snapshot, expected


def main():
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("Use a GitHub-hosted runner.")
    parser = argparse.ArgumentParser()
    parser.add_argument("arm", choices=("native", "dataforge"))
    parser.add_argument("seed")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    def arm(raw):
        # Charge both procedures for the identical strict schema check.
        validated = Snapshot.model_validate(raw)
        if args.arm == "native":
            return native(validated.model_dump())
        return dataforge(validated)

    result = {
        "arm": args.arm,
        "seed": args.seed,
        "scope": "synthetic, generated parameter draw within published families, no ERP or model",
        "operator_seconds": None,
        "includes": "strict snapshot validation, decision and output check, excludes imports and fixture generation",
        "queries": 0,
        "sizes": [],
    }
    for size in (1, 10, 100, 1000):
        draw = list(cases(args.seed, size))
        raw = json.dumps(draw, sort_keys=True).encode()
        stats = Counter(
            incorrect_repair=0,
            missed_repair=0,
            false_completion=0,
            unnecessary_hold=0,
            wrong_diagnosis=0,
            invalid_result=0,
        )
        start = time.perf_counter()
        for snapshot, expected in draw:
            answer = arm(snapshot)
            stats[answer[0]] += 1
            stats["invalid_result"] += answer != expected
            stats["incorrect_repair"] += answer[0] == "repair" and answer != expected
            stats["missed_repair"] += expected[0] == "repair" and answer != expected
            stats["false_completion"] += answer[0] != "held" and answer != expected
            stats["unnecessary_hold"] += answer[0] == "held" and expected[0] != "held"
            stats["wrong_diagnosis"] += answer[1] != expected[1]
        elapsed = time.perf_counter() - start
        assert json.dumps(draw, sort_keys=True).encode() == raw
        result["sizes"].append(
            dict(
                count=size,
                fixture_sha256=hashlib.sha256(raw).hexdigest(),
                seconds=elapsed,
                process_peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                **stats,
            )
        )
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
        if stats["invalid_result"]:
            raise RuntimeError("At least one disposition, projected balance or reason was wrong.")


if __name__ == "__main__":
    main()
