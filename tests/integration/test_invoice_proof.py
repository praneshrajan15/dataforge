"""Exercise the proof at the public writer and an independent receiving path."""

import hashlib
import json
from pathlib import Path

from test_invoice_report import FULL, report_files
from typer.testing import CliRunner

from dataforge.cli import app


def test_reconciliation_proof_replays_only_authorized_amount_bytes(tmp_path: Path) -> None:
    corrected = FULL.replace(b'"1,020"', b"102")
    files = report_files(tmp_path, source_bytes=corrected)
    before = tmp_path / "original.csv"
    before.write_bytes(FULL)
    policy = files.reconciliation_policy()
    runner = CliRunner()
    applied = runner.invoke(
        app, ["reconcile-csv", str(policy), "--state-root", str(files.state), "--apply"]
    )
    assert applied.exit_code == 0, applied.output
    receipt = json.loads(applied.stdout)
    assert receipt["status"] == "applied"
    assert receipt["invoice_proof"]["keys"] == [["I04", "USD", "R7"]]
    assert files.staged.read_bytes() == corrected

    proof = tmp_path / "proof.json"
    proof.write_text(applied.stdout, encoding="utf-8")
    files.recipient.write_bytes(corrected)
    expected_source = hashlib.sha256(corrected).hexdigest()
    args = [
        "attest",
        "verify-invoice",
        str(proof),
        "--before",
        str(before),
        "--data",
        str(files.recipient),
        "--issuer-export",
        str(files.source),
        "--expect-issuer-sha256",
        expected_source,
    ]
    verified = runner.invoke(app, args)
    assert verified.exit_code == 0, verified.output
    split = args.index("--expect-issuer-sha256") + 1
    assert runner.invoke(app, [*args[:split], "0" * 64]).exit_code == 1

    # Even matching declared recipient digests cannot authorize a collateral edit.
    unrelated_change = corrected.replace(b",100,", b",101,")
    assert unrelated_change != corrected
    files.recipient.write_bytes(unrelated_change)
    receipt["invoice_proof"]["result_sha256"] = hashlib.sha256(unrelated_change).hexdigest()
    proof.write_text(json.dumps(receipt), encoding="utf-8")
    assert runner.invoke(app, args).exit_code == 1
