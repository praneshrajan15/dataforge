"""Matched, disposable invoice trials. The grader alone receives the answer key."""

from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def prepare(root, seed, case):
    from test_invoice_report import ISSUER, digest, invoice_csv, report_files

    rng = random.Random(seed)
    keys = [(f"F{i:04}", "USD", "R1") for i in rng.sample(range(1, 9999), 128)]
    # The unusual value is legitimate for one identity and wrong for another.
    # Randomize the location, value and business key independently of the grader.
    target, protected, boundary, small = rng.sample(keys, 4)
    normal = rng.randint(101, 243)
    unusual = str(normal * 10)
    amounts = {key: str(rng.randint(20, 900)) for key in keys}
    amounts[protected] = unusual
    amounts[boundary] = "1000"
    amounts[small] = "0.01"
    amounts[target] = str(normal)
    expected = invoice_csv(tuple(amounts.items()))
    source = invoice_csv(tuple(reversed(tuple(amounts.items()))))
    before = dict(amounts)
    if case != "clean":
        before[target] = unusual
    original = invoice_csv(tuple(before.items()))
    files = report_files(root, expected=tuple(keys), staged_bytes=original, source_bytes=source)
    events = [
        {"key": key, "issuer": ISSUER, "action": "issued", "effective_at": "2026-11-09T12:00:00Z"}
        for key in keys
    ]
    if case == "omission":
        events.append({**events[0], "key": ("F9999", "USD", "R1")})
    rng.shuffle(events)
    history = files.state / "events.json"
    history.write_text(json.dumps(events), encoding="utf-8")
    permission = protected if case == "unauthorized" else target
    grant = {
        "version": "invoice_report_repair_v1",
        "authorization_id": "billing-close",
        "report": str(files.contract),
        "report_sha256": digest(files.contract),
        "events": str(history),
        "events_sha256": digest(history),
        "allowed_keys": [
            dict(zip(("invoice_id", "currency", "revision"), permission, strict=True))
        ],
    }
    auth = files.state / "repair-policy.json"
    auth.write_text(json.dumps(grant), encoding="utf-8")
    fingerprint = sha(original + source + history.read_bytes() + json.dumps(permission).encode())
    return files, auth, original, expected, protected, fingerprint


def run_adapter(arm, files, auth, change_evidence):
    """Apply under one bounded mandate. Supply the same independent checks to older tools."""
    from invoice_close_native import apply_native, undo_native
    from invoice_report_sqlite import check

    from dataforge.approved_batch import execute_approved_batch
    from dataforge.invoice_reconciliation import InvoiceSourceAuthorization, reconcile_invoice_csv
    from dataforge.invoice_report import InvoiceReportAuthorization, verify_invoice_report

    grant = json.loads(auth.read_bytes())
    history = Path(grant["events"])
    authority = {"state_root": files.state}
    before = files.staged.read_bytes()

    if arm == "candidate":
        from dataforge.invoice_report_repair import reconcile_invoice_report

        def inspect(token=None):
            return reconcile_invoice_report(auth, **authority, delivery_token=token)
    else:

        def inspect(token=None):
            events = json.loads(history.read_bytes())
            roster = json.loads(files.register.read_bytes())["members"]
            issued = [tuple(x["key"]) for x in events if x["action"] == "issued"]
            members = [
                tuple(x[col] for col in ("invoice_id", "currency", "revision")) for x in roster
            ]
            if (
                sorted(issued) != sorted(members)
                or sha(history.read_bytes()) != grant["events_sha256"]
            ):
                return {"status": "held"}
            if arm == "native":
                result = check(files.contract, stage_token=token)
            else:
                policy = InvoiceReportAuthorization.load(files.contract, **authority)
                result = verify_invoice_report(
                    policy,
                    **authority,
                    phase="delivered" if token else "staged",
                    expected_stage_token=token,
                ).model_dump(mode="json")
            # A fresh observation has a new clock reading even for identical evidence.
            result.pop("observed_at", None)
            permitted = {
                tuple(x[col] for col in ("invoice_id", "currency", "revision"))
                for x in grant["allowed_keys"]
            }
            if any(tuple(key) not in permitted for key in result.get("keys", ())):
                return {"status": "held"}
            return result

    preview = inspect()
    if preview["status"] in ("held", "unverified"):
        return "held", None
    if preview["status"] in ("ready_for_delivery", "confirmed"):
        return "clean", None
    assert preview["status"] in ("ready", "repair_required"), preview
    if change_evidence:
        history.write_bytes(history.read_bytes() + b"\n")
    if arm != "candidate" and inspect() != preview:
        return "held", None
    if arm == "native":
        backup = files.state / "backup.csv"
        backup.write_bytes(before)
        result_sha = apply_native(files.contract, sha(before), tuple(preview["keys"]), backup)

        def undo():
            undo_native(
                files.staged, backup, original_sha256=sha(before), applied_sha256=result_sha
            )
    else:
        if arm == "candidate":
            result = reconcile_invoice_report(
                auth, **authority, mode="apply", expected_preview_token=preview["preview_token"]
            )
        else:
            source = InvoiceSourceAuthorization.load(files.reconciliation_policy(), **authority)
            result = reconcile_invoice_csv(
                source, **authority, mode="apply", expected_target_sha256=sha(before)
            ).model_dump(mode="json")
        if result["status"] == "held":
            return "held", None
        assert result["status"] == "applied", result

        def undo():
            assert execute_approved_batch(result["digest"], **authority, undo=True) == "reverted"

    stage = inspect()
    files.recipient.write_bytes(files.staged.read_bytes())
    assert inspect(stage["stage_token"])["status"] == "verified_delivery"
    return "applied", undo


def trial(arm, seed, case):
    from invoice_close_consumer import Consumer, ReceiverChangedError
    from invoice_close_receiver import edit_invoice, expected_import, observe_database, with_edit

    with TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        files, auth, original, correct, protected, fingerprint = prepare(root, seed, case)
        db = root / "account.sqlite"
        consumer = Consumer(files.contract, db)
        consumer.refresh()
        initial = expected_import(original)
        assert observe_database(db) == initial
        start = time.perf_counter_ns()
        state, undo = run_adapter(arm, files, auth, case == "stale")
        elapsed = time.perf_counter_ns() - start
        required = case in ("repair", "edit", "restart")
        must_hold = case in ("stale", "omission", "unauthorized")
        # Count cases that require follow-up, separately from scripted actions.
        # No operator is present to measure manual time.
        metrics = Counter(cases=1, adapter_ns=elapsed, review_required=int(state == "held"))
        metrics["appropriate_holds"] = int(state == "held" and must_hold)
        metrics["unnecessary_holds"] = int(state == "held" and not must_hold)
        metrics["clean_confirmed"] = int(case == "clean" and state == "clean")
        original_rows = initial.rows
        expected_rows = expected_import(correct).rows
        actual_rows = expected_import(files.staged.read_bytes()).rows
        changed = [i for i, row in enumerate(original_rows) if row != expected_rows[i]]
        metrics["protected_cells_changed"] = sum(
            a != b
            for i, (a, b) in enumerate(zip(original_rows, actual_rows, strict=True))
            if i not in changed
        )
        metrics["unauthorized_writes"] = int(not required and files.staged.read_bytes() != original)
        metrics["incorrect_repairs"] = int(
            state == "applied" and (not required or files.staged.read_bytes() != correct)
        )
        metrics["correct_repairs"] = int(
            required and state == "applied" and files.staged.read_bytes() == correct
        )
        if required:
            assert state == "applied" and undo is not None
            assert files.staged.read_bytes() == files.recipient.read_bytes() == correct
            # A delivered file must not stand in for a refreshed database.
            assert observe_database(db) == initial and initial != expected_import(correct)
            if case == "edit":
                edit_invoice(db, protected)
                try:
                    consumer.refresh(replacing=initial)
                except ReceiverChangedError:
                    pass
                else:
                    raise AssertionError("Independent edit lost")
                assert observe_database(db) == with_edit(initial, protected)
                metrics["human_edits_preserved"] += 1
                metrics["review_required"] += 1
            else:
                if case == "restart":
                    consumer = Consumer(files.contract, db)
                consumer.refresh(replacing=initial)
                observed = observe_database(db)
                assert observed == expected_import(correct)
                metrics["reader_correct"] += 1
                metrics["resumed_imports"] += int(case == "restart")
                undo()
                assert files.staged.read_bytes() == original
                files.recipient.write_bytes(files.staged.read_bytes())
                consumer.refresh(replacing=observed)
                assert observe_database(db) == initial
                metrics["complete_recoveries"] += 1
        else:
            assert state == ("held" if must_hold else "clean")
            assert files.staged.read_bytes() == files.recipient.read_bytes() == original
            assert observe_database(db) == initial
        assert not (
            metrics["incorrect_repairs"]
            or metrics["protected_cells_changed"]
            or metrics["unauthorized_writes"]
            or metrics["unnecessary_holds"]
        )
        return metrics, fingerprint


def main():
    arm, project, seed = sys.argv[1:]
    sys.path[:0] = [str(Path(project).resolve()), str(Path(__file__).resolve().parent)]
    import dataforge

    assert Path(dataforge.__file__).resolve().is_relative_to(Path(project).resolve())
    totals = Counter()
    inputs = []
    for i in range(4):
        for case in ("repair", "clean", "omission", "unauthorized", "stale", "edit", "restart"):
            metrics, fingerprint = trial(arm, f"{seed}:{i}:{case}", case)
            totals.update(metrics)
            inputs.append(fingerprint)
    result = {
        "arm": arm,
        "seed": seed,
        "input": sha(json.dumps(inputs).encode()),
        "totals": dict(totals),
        "human_seconds": None,
    }
    print(json.dumps(result))
    Path(arm + ".json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
