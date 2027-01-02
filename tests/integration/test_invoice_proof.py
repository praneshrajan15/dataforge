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


def test_rule_backed_v2_cli_replay_uses_receipt_rules(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    before = work / "original.csv"
    before_bytes = (
        b"invoice_id,currency,revision,amount,amount_basis\n"
        b"INV-1,USD,1,12500,gross_total_usd_minor\n"
    )
    before.write_bytes(before_bytes)
    target.write_bytes(before_bytes)
    issuer_bytes = (
        b"invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        b"INV-1,USD,1,125.00,billing,2026-12-r1,gross_total_usd_major\n"
    )
    issuer.write_bytes(issuer_bytes)
    issuer_sha = hashlib.sha256(issuer_bytes).hexdigest()
    rule = {
        "version": "guarded_repair_rule_v1",
        "rule_id": "cents-fix",
        "template": "minor_to_major_scale",
        "target_column": "amount",
        "scope_predicate": {"amount_basis": "gross_total_usd_minor"},
        "allow_global_scope": False,
        "parameters": {"divisor": "100"},
        "mapping": {},
        "evidence_id": "notice-1",
        "source_basis": "gross_total_usd_minor",
        "target_basis": "gross_total_usd_major",
        "calibration_digest": "b" * 64,
        "expires_edition": "2026-12-r9",
        "psi_limit": 0.25,
        "status": "active",
    }
    auth = state / "auth.json"
    auth.write_text(
        json.dumps(
            {
                "version": "invoice_evidence_v2",
                "authorization_id": "cli-rule-replay",
                "target": str(target.resolve()),
                "source": str(issuer.resolve()),
                "source_sha256": issuer_sha,
                "issuer": "billing",
                "edition": "2026-12-r1",
                "active_rules": [rule],
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    applied = runner.invoke(
        app, ["reconcile-csv", str(auth), "--state-root", str(state), "--apply"]
    )
    assert applied.exit_code == 0, applied.output
    receipt = json.loads(applied.stdout)
    assert receipt["status"] == "applied"
    proof = tmp_path / "proof.json"
    proof.write_text(applied.stdout, encoding="utf-8")
    args = [
        "attest",
        "verify-invoice",
        str(proof),
        "--before",
        str(before),
        "--data",
        str(target),
        "--issuer-export",
        str(issuer),
        "--expect-issuer-sha256",
        issuer_sha,
    ]
    verified = runner.invoke(app, args)
    assert verified.exit_code == 0, verified.output

    rules_path = tmp_path / "rules.json"
    rules_path.write_text(json.dumps([rule]), encoding="utf-8")
    supplied = runner.invoke(app, [*args, "--rules", str(rules_path)])
    assert supplied.exit_code == 0, supplied.output

    stripped = dict(receipt)
    stripped["proof"] = dict(receipt["proof"])
    stripped["proof"]["active_rules"] = []
    proof.write_text(json.dumps(stripped), encoding="utf-8")
    missing = runner.invoke(app, args)
    assert missing.exit_code == 1
    recovered = runner.invoke(app, [*args, "--rules", str(rules_path)])
    assert recovered.exit_code == 0, recovered.output
