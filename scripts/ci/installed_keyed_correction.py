"""Qualify a wheel installation through the same commands the owner uses."""

import csv
import hashlib
import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory


def cli(root, *args, ok=True, confirmation="", program="dataforge"):
    exe = Path(sysconfig.get_path("scripts")) / (program + (".exe" if os.name == "nt" else ""))
    result = subprocess.run(
        [exe, *args], cwd=root, input=confirmation, capture_output=True, text=True
    )
    assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
    return result


def check_saved_keyed_review(root):
    source = root / "delayed.csv"
    request = root / "request.json"
    review = root / "delayed-review.json"
    state = root / "delayed-state"
    initial = b"invoice_id,amount\n004,100\n4,100\n"
    reordered = b"invoice_id,amount\n4,100\n004,100\n"
    change = {
        "where": {"invoice_id": "004"},
        "column": "amount",
        "expected_old_value": "100",
        "new_value": "90",
    }
    source.write_bytes(initial)
    request.write_text(json.dumps([change]), encoding="utf-8")
    planned = cli(
        root, "plan-batch", source, "--changes", request, "--out", review, "--keyed-review"
    )
    digest = json.loads(planned.stdout)["digest"]
    saved = review.read_bytes()
    request.unlink()
    approve = ("approve-batch", review, "--state-root", state)
    source.write_bytes(reordered)
    stale = cli(root, *approve, ok=False, confirmation=digest + "\n")
    assert "Type the full reviewed digest" not in stale.stderr
    assert not state.exists() and source.read_bytes() == reordered
    source.write_bytes(initial)
    for field, value in (
        ("where", {"invoice_id": "4"}),
        ("expected_old_value", "99"),
        ("new_value", "80"),
    ):
        altered = json.loads(saved)
        altered["changes"][0][field] = value
        review.write_text(json.dumps(altered), encoding="utf-8")
        cli(root, *approve, ok=False, confirmation=digest + "\n")
        assert not state.exists()
    altered = json.loads(saved)
    altered["batch"]["edits"][0]["row"] = 1
    review.write_text(json.dumps(altered), encoding="utf-8")
    cli(root, *approve, ok=False, confirmation=digest + "\n")
    assert not state.exists()
    review.write_bytes(saved)
    result = cli(root, *approve, confirmation=digest + "\n")
    displayed, separator, shown_digest = result.stderr.partition("\nSHA-256 ")
    assert separator and shown_digest.startswith(digest)
    assert json.loads(displayed)["changes"] == [change]
    assert json.loads(result.stdout)["digest"] == digest
    inspect = ("batch-status", digest, "--state-root", state)
    assert json.loads(cli(root, *inspect).stdout)["source_state"] == "before"
    source.write_bytes(reordered)
    cli(root, "apply-batch", digest, "--state-root", state, ok=False)
    assert source.read_bytes() == reordered
    source.write_bytes(initial)
    cli(root, "apply-batch", digest, "--state-root", state)
    applied = source.read_bytes()
    assert set(applied.splitlines()[1:]) == {b"004,90", b"4,100"}
    status = json.loads(cli(root, *inspect).stdout)
    assert status["source_state"] == "intended_after" and status["status"] == "applied"
    changed = applied.replace(b"\n4,100", b"\n4,120")
    source.write_bytes(changed)
    status = json.loads(cli(root, *inspect).stdout)
    assert status["source_state"] == "neither" and status["status"] == "applied"
    cli(root, "undo-batch", digest, "--state-root", state, ok=False)
    assert source.read_bytes() == changed
    source.unlink()
    assert json.loads(cli(root, *inspect, ok=False).stderr)["status"] == "held"
    source.write_bytes(applied)
    cli(root, "undo-batch", digest, "--state-root", state)
    assert source.read_bytes() == initial
    status = json.loads(cli(root, *inspect).stdout)
    assert status["source_state"] == "before" and status["status"] == "reverted"
    return {
        "returned_to_saved_review": True,
        "before_approval_stale_plan_held": True,
        "after_approval_stale_write_held": True,
        "altered_reviews_held": 4,
        "source_states_checked": ["before", "intended_after", "neither"],
        "changed_source_undo_held": True,
        "missing_source_inspection_held": True,
    }


def check_wheel_compatibility(legacy_python):
    from dataforge.approved_batch import ApprovedBatch

    def legacy(root, *args, confirmation=""):
        result = subprocess.run(
            [legacy_python, "-I", "-m", "dataforge", *map(str, args)],
            cwd=root,
            input=confirmation,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(result.stdout)

    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        source = root / "invoice.csv"
        state = root / "private"
        initial = b"invoice_id,amount\n004,100\n4,100\n"
        source.write_bytes(initial)
        target = ("--state-root", state)
        v1 = ApprovedBatch.model_validate(
            {
                "backend": "csv",
                "target": str(source),
                "source_sha256": hashlib.sha256(initial).hexdigest(),
                "edits": [{"row": 0, "column": "amount", "old_value": "100", "new_value": "90"}],
            }
        )
        path = root / "published-format.json"
        path.write_text(v1.model_dump_json(), encoding="utf-8")
        old_digest = v1.sha256()
        assert (
            legacy(root, "approve-batch", path, *target, confirmation=old_digest + "\n")["digest"]
            == old_digest
        )
        assert legacy(root, "apply-batch", old_digest, *target)["status"] == "applied"
        status = json.loads(cli(root, "batch-status", old_digest, *target).stdout)
        assert status["digest"] == old_digest and status["source_state"] == "intended_after"
        cli(root, "undo-batch", old_digest, *target)
        assert source.read_bytes() == initial

        request = root / "corrections.json"
        request.write_text(
            '[{"where":{"invoice_id":"004"},"column":"amount",'
            '"expected_old_value":"100","new_value":"90"}]',
            encoding="utf-8",
        )
        path = root / "keyed-review.json"
        result = cli(
            root, "plan-batch", source, "--changes", request, "--out", path, "--keyed-review"
        )
        digest = json.loads(result.stdout)["digest"]
        cli(root, "approve-batch", path, *target, confirmation=digest + "\n")
        cli(root, "apply-batch", digest, *target)
        assert legacy(root, "undo-batch", digest, *target)["status"] == "reverted"
        assert source.read_bytes() == initial
        return {"published_to_candidate_undo": True, "candidate_to_published_undo": True}


def prepare_keyed_edit(root, *, invoice_id="004", old_amount="100"):
    """Create and approve the exact CSV change through the installed CLI."""
    source = root / "invoices.csv"
    corrections = root / "corrections.json"
    change = {
        "where": {"invoice_id": invoice_id},
        "column": "amount",
        "expected_old_value": old_amount,
        "new_value": "90",
    }
    initial = b"invoice_id,amount\n004,100\n4,1000\n"
    source.write_bytes(initial)
    corrections.write_text(json.dumps([change]), encoding="utf-8")
    args = ("plan-batch", "invoices.csv", "--changes", "corrections.json", "--out", "plan.json")
    planned = cli(root, *args)
    assert json.loads(planned.stderr) == change
    digest = json.loads(planned.stdout)["digest"]
    plan = root / "plan.json"
    batch = json.loads(plan.read_bytes())
    assert batch["source_sha256"] == hashlib.sha256(initial).hexdigest()
    assert not (root / ".dataforge").exists()
    assert source.read_bytes() == initial
    cli(root, *args, ok=False)
    assert json.loads(plan.read_bytes()) == batch
    cli(root, "apply-batch", digest, ok=False)
    cli(root, "approve-batch", "plan.json", confirmation=digest + "\n")
    reordered = b"invoice_id,amount\n4,1000\n004,100\n"
    source.write_bytes(reordered)
    cli(root, "apply-batch", digest, ok=False)
    assert source.read_bytes() == reordered
    source.write_bytes(initial)
    return args, digest


def observe_keyed_edit(root, digest):
    """Reopen the persisted CSV after apply and undo."""
    source = root / "invoices.csv"
    original = source.read_bytes()
    applied = cli(root, "apply-batch", digest)
    with source.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    undone = cli(root, "undo-batch", digest)
    restored = source.read_bytes()
    return {
        "apply_exit": applied.returncode,
        "rows": rows,
        "undo_exit": undone.returncode,
        "original_sha256": hashlib.sha256(original).hexdigest(),
        "restored_exact": restored == original,
        "restored_sha256": hashlib.sha256(restored).hexdigest(),
    }


def run():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        args, digest = prepare_keyed_edit(root)
        source = root / "invoices.csv"
        corrections = root / "corrections.json"
        plan = root / "plan.json"
        initial = source.read_bytes()
        change = json.loads(corrections.read_bytes())[0]
        observed = observe_keyed_edit(root, digest)
        assert observed["rows"] == [
            ["invoice_id", "amount"],
            ["004", "90"],
            ["4", "1000"],
        ]
        assert source.read_bytes() == initial
        plan.unlink()
        cli(root, "apply-batch", digest, ok=False)
        fresh = json.loads(cli(root, *args, "--review-id", "second-review").stdout)["digest"]
        assert fresh != digest
        cli(root, "apply-batch", fresh, ok=False)
        cli(root, "approve-batch", "plan.json", confirmation=fresh + "\n")
        cli(root, "apply-batch", fresh)
        cli(root, "undo-batch", fresh)
        assert source.read_bytes() == initial
        plan.unlink()
        invalid = [
            (initial + b"4,75\n", [change]),
            (initial + b"8,10,extra\n", [change]),
            (initial, [change, dict(change, where={"invoice_id": "missing"})]),
            (initial, [dict(change, expected_old_value="99")]),
            (initial, [dict(change, column="invoice_id", expected_old_value="004")]),
            (initial, [change, change]),
            (initial, [dict(change, where={"invoice_id": 4})]),
            (initial, [dict(change, expected_old_value=None)]),
            (initial, [dict(change, where={"invoice_id": "004", "amount": "100"})]),
            (initial, [change, dict(change, where={"amount": "1000"})]),
        ]
        for input_bytes, changes in invalid:
            source.write_bytes(input_bytes)
            corrections.write_text(json.dumps(changes), encoding="utf-8")
            cli(root, *args, ok=False)
            assert not plan.exists() and source.read_bytes() == input_bytes
        demo = json.loads(cli(root, "quickstart", "--json").stdout)
        assert demo["observations"] == {
            "source_after_apply": True,
            "recipient_after_apply": False,
            "recipient_after_refresh": True,
            "source_restored_byte_for_byte": True,
            "recipient_after_undo_matches_original": False,
            "recipient_after_undo_refresh_matches_original": True,
        }
        original = root / "original.csv"
        original.write_bytes(initial)
        receiver = root / "received.csv"

        def check(data, expected_status):
            receiver.write_bytes(data)
            process = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "dataforge.examples.check_invoices",
                    str(original),
                    str(receiver),
                    "--after-correction",
                ],
                cwd=root,
                capture_output=True,
            )
            assert process.returncode == expected_status, process.stderr

        check(b"invoice_id,amount\n4,1000\n004,90\n", 0)
        check(b"invoice_id,amount\n004,90\n4,100\n", 1)
        check(b"invoice_id,amount\n004,90\n4,1000\n4,1000\n", 1)
        source.write_bytes(initial)
        for col in ("invoice_id", "amount"):
            hook = cli(
                root,
                "--relation",
                "main.invoices",
                "--column",
                col,
                "--mode",
                "apply",
                "--input-csv",
                str(source),
                "--target-path",
                str(root / "target"),
                program="dataforge-dbt",
            )
            files = list((root / "target" / "dataforge_txns").glob("*.jsonl"))
            (receipt_file,) = [
                path for path in files if json.loads(path.read_bytes())["column"] == col
            ]
            receipt = json.loads(receipt_file.read_bytes())
            assert str(receipt_file) in hook.stderr
            assert receipt["inspected_target"] == str(source.resolve())
            assert receipt["outcome"] == "export_inspected" and receipt["apply_receipt"] is None
        assert len(files) == 2 and source.read_bytes() == initial
        return {
            "saved_keyed_review": check_saved_keyed_review(root),
            "installed_dbt_export_receipts": len(files),
            "planned_digest": digest,
            "invalid_plans_held": len(invalid),
            "reordered_source_held": True,
            "fresh_approval_after_undo": fresh != digest,
            "delivered_rows_checked": 2,
            "quickstart": demo["observations"],
            "receiver_controls": 3,
        }


if __name__ == "__main__":
    evidence = run()
    if len(sys.argv) > 2:
        evidence["wheel_compatibility"] = check_wheel_compatibility(Path(sys.argv[2]).resolve())
    Path(sys.argv[1]).write_text(json.dumps(evidence, indent=2), encoding="utf-8")
