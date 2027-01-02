"""Integration tests for invoice_evidence_v2 and journal-free receiver replay."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dataforge.cli import app
from dataforge.invoice_evidence import (
    InvoiceEvidenceAuthorization,
    SupplementalPage,
    reconcile_invoice_evidence,
)
from dataforge.invoice_proof import verify_invoice_evidence_proof
from dataforge.rules import GuardedRule


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_csv(path: Path, text: str) -> str:
    data = text.encode("utf-8")
    path.write_bytes(data)
    return _sha(data)


def test_cancelling_total_detected_and_repaired_with_independent_replay(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()

    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    # +250 on INV-1 and -250 on INV-2: totals match (300 == 300), rows are wrong!
    _write_csv(
        target,
        "invoice_id,currency,revision,amount\nINV-1,USD,1,350.00\nINV-2,USD,1,-50.00\n",
    )
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n"
        "INV-2,USD,1,200.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    policy = InvoiceEvidenceAuthorization(
        authorization_id="cancel-1",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
    )
    # INV-2 has invalid negative amount in major basis -> held in all_or_nothing!
    held = reconcile_invoice_evidence(policy, state_root=state, mode="preview")
    assert held.status == "held"
    assert any(v.code == "invalid_amount" for v in held.row_verdicts)

    # Now use positive cancelling pair: 350 / 50 vs 100 / 300 (both total 400).
    before_bytes = b"invoice_id,currency,revision,amount\nINV-1,USD,1,350.00\nINV-2,USD,1,50.00\n"
    target.write_bytes(before_bytes)
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n"
        "INV-2,USD,1,300.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    policy2 = policy.model_copy(
        update={"authorization_id": "cancel-2", "source_sha256": issuer_sha}
    )
    receipt = reconcile_invoice_evidence(policy2, state_root=state, mode="apply")
    assert receipt.status == "applied"
    assert receipt.cancelling_error_detected is True
    assert receipt.net_delta == "0.00"
    assert receipt.abs_row_delta == "500.00"
    assert receipt.row_verdicts[0].cancelling_partner_keys == (("INV-2", "USD", "1"),)

    # Independent receiver replay with zero access to state_root journal.
    replayed = verify_invoice_evidence_proof(
        receipt.model_dump_json().encode(),
        before=before_bytes,
        result=target.read_bytes(),
        issuer_export=issuer.read_bytes(),
        expected_issuer_sha256=issuer_sha,
    )
    assert replayed.cancelling_error_detected is True
    assert replayed.repaired_keys == (("INV-1", "USD", "1"), ("INV-2", "USD", "1"))


def test_row_scoped_budgeted_supplemental_leaves_target_untouched(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()

    target = work / "invoices.csv"
    staged = work / "staged.csv"
    held = work / "held.csv"
    issuer = state / "issuer.csv"
    supp = state / "vendor_b_amendment.csv"

    before_text = (
        "invoice_id,currency,revision,amount\n"
        "INV-1,USD,1,120.00\n"
        "INV-2,USD,1,50.00\n"
        "INV-3,USD,1,999.00\n"
    )
    _write_csv(target, before_text)
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,100.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    supp_sha = _write_csv(
        supp,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-2,USD,1,75.00,billing,2026-12-r1,gross_total_usd_major\n",
    )

    policy = InvoiceEvidenceAuthorization(
        authorization_id="row-scoped-1",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
        release_mode="row_scoped",
        staged_output=str(staged.resolve()),
        held_output=str(held.resolve()),
        budget=2,
        supplemental_pages=(
            SupplementalPage(
                page_id="vendor-b",
                path=str(supp.resolve()),
                sha256=supp_sha,
                cost=1,
                firm=True,
                scope_keys=("INV-2",),
            ),
        ),
    )
    receipt = reconcile_invoice_evidence(policy, state_root=state, mode="apply")
    assert receipt.status == "staged"
    assert receipt.budget_used == 1
    assert receipt.budget_remaining == 1
    # Original target must be completely untouched.
    assert target.read_text(encoding="utf-8") == before_text
    assert "INV-1,USD,1,100.00" in staged.read_text(encoding="utf-8")
    assert "INV-2,USD,1,75.00" in staged.read_text(encoding="utf-8")
    assert "INV-3,USD,1,999.00,missing_evidence" in held.read_text(encoding="utf-8")

    # Verify proof without journal access (must supply trusted supplemental digest).
    verified = verify_invoice_evidence_proof(
        receipt.model_dump_json().encode(),
        before=target.read_bytes(),
        result=staged.read_bytes(),
        held=held.read_bytes(),
        issuer_export=issuer.read_bytes(),
        expected_issuer_sha256=issuer_sha,
        supplemental_exports={"vendor-b": supp.read_bytes()},
        expected_supplemental_sha256={"vendor-b": supp_sha},
    )
    assert verified.held_keys == (("INV-3", "USD", "1"),)


def test_guarded_rule_transform_verified_and_contradiction_held(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"

    _write_csv(
        target,
        "invoice_id,currency,revision,amount,amount_basis\n"
        "INV-1,USD,1,12500,gross_total_usd_minor\n",
    )
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,125.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    good_rule = GuardedRule(
        rule_id="cents-fix",
        template="minor_to_major_scale",
        target_column="amount",
        scope_predicate={"amount_basis": "gross_total_usd_minor"},
        parameters={"divisor": "100"},
        evidence_id="notice-1",
        source_basis="gross_total_usd_minor",
        target_basis="gross_total_usd_major",
        calibration_digest="b" * 64,
        expires_edition="2026-12-r9",
        status="active",
    )
    policy = InvoiceEvidenceAuthorization(
        authorization_id="rule-ok",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
        active_rules=(good_rule,),
    )
    receipt = reconcile_invoice_evidence(policy, state_root=state, mode="preview")
    assert receipt.status == "ready"
    assert receipt.row_verdicts[0].code == "repaired_by_rule_and_evidence"

    # Now poison the authoritative issuer amount -> rule must auto-suspend and row must hold.
    bad_issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,999.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    bad_policy = policy.model_copy(
        update={"authorization_id": "rule-bad", "source_sha256": bad_issuer_sha}
    )
    bad_receipt = reconcile_invoice_evidence(bad_policy, state_root=state, mode="preview")
    assert bad_receipt.status == "held"
    assert len(bad_receipt.rule_suspensions) == 1
    assert bad_receipt.rule_suspensions[0].reason == "authoritative_contradiction"


def _minor_scale_rule() -> GuardedRule:
    return GuardedRule(
        rule_id="cents-fix",
        template="minor_to_major_scale",
        target_column="amount",
        scope_predicate={"amount_basis": "gross_total_usd_minor"},
        parameters={"divisor": "100"},
        evidence_id="notice-1",
        source_basis="gross_total_usd_minor",
        target_basis="gross_total_usd_major",
        calibration_digest="b" * 64,
        expires_edition="2026-12-r9",
        status="active",
    )


def test_rule_backed_apply_replays_from_receipt_rules(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    before_bytes = (
        b"invoice_id,currency,revision,amount,amount_basis\n"
        b"INV-1,USD,1,12500,gross_total_usd_minor\n"
    )
    target.write_bytes(before_bytes)
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,125.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    rule = _minor_scale_rule()
    policy = InvoiceEvidenceAuthorization(
        authorization_id="rule-replay",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
        active_rules=(rule,),
    )
    receipt = reconcile_invoice_evidence(policy, state_root=state, mode="apply")
    assert receipt.status == "applied"
    assert target.read_bytes() == (
        b"invoice_id,currency,revision,amount,amount_basis\n"
        b"INV-1,USD,1,125.00,gross_total_usd_minor\n"
    )
    assert receipt.proof is not None
    assert receipt.proof.rule_applications
    assert receipt.proof.active_rules == (rule,)

    replayed = verify_invoice_evidence_proof(
        receipt.model_dump_json().encode(),
        before=before_bytes,
        result=target.read_bytes(),
        issuer_export=issuer.read_bytes(),
        expected_issuer_sha256=issuer_sha,
    )
    assert replayed.repaired_keys == (("INV-1", "USD", "1"),)

    supplied = verify_invoice_evidence_proof(
        receipt.model_dump_json().encode(),
        before=before_bytes,
        result=target.read_bytes(),
        issuer_export=issuer.read_bytes(),
        expected_issuer_sha256=issuer_sha,
        active_rules=(rule,),
    )
    assert supplied.rule_applications == receipt.proof.rule_applications


def test_rule_backed_replay_fails_closed_without_executable_rules(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    before_bytes = (
        b"invoice_id,currency,revision,amount,amount_basis\n"
        b"INV-1,USD,1,12500,gross_total_usd_minor\n"
    )
    target.write_bytes(before_bytes)
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,125.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    rule = _minor_scale_rule()
    policy = InvoiceEvidenceAuthorization(
        authorization_id="rule-replay-closed",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
        active_rules=(rule,),
    )
    receipt = reconcile_invoice_evidence(policy, state_root=state, mode="apply")
    assert receipt.status == "applied"
    stripped = json.loads(receipt.model_dump_json())
    stripped["proof"]["active_rules"] = []
    with pytest.raises(ValueError, match="executable"):
        verify_invoice_evidence_proof(
            json.dumps(stripped).encode(),
            before=before_bytes,
            result=target.read_bytes(),
            issuer_export=issuer.read_bytes(),
            expected_issuer_sha256=issuer_sha,
        )


def test_psi_suspended_rule_receipt_replays_from_proof_scores(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    staged = work / "staged.csv"
    held = work / "held.csv"
    issuer = state / "issuer.csv"
    before_bytes = (
        b"invoice_id,currency,revision,amount,amount_basis\n"
        b"INV-1,USD,1,12500,gross_total_usd_minor\n"
        b"INV-2,USD,1,10.00,gross_total_usd_major\n"
    )
    target.write_bytes(before_bytes)
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,125.00,billing,2026-12-r1,gross_total_usd_major\n"
        "INV-2,USD,1,10.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    policy = InvoiceEvidenceAuthorization(
        authorization_id="psi-replay",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
        release_mode="row_scoped",
        staged_output=str(staged.resolve()),
        held_output=str(held.resolve()),
        active_rules=(_minor_scale_rule(),),
        reference_scores=tuple([0.95] * 40),
        live_scores=tuple([0.1] * 40),
    )
    receipt = reconcile_invoice_evidence(policy, state_root=state, mode="apply")
    assert receipt.status == "staged"
    assert receipt.rule_suspensions[0].reason == "psi_drift"
    assert receipt.proof is not None
    assert receipt.proof.reference_scores == tuple([0.95] * 40)
    assert receipt.proof.live_scores == tuple([0.1] * 40)

    replayed = verify_invoice_evidence_proof(
        receipt.model_dump_json().encode(),
        before=before_bytes,
        result=staged.read_bytes(),
        held=held.read_bytes(),
        issuer_export=issuer.read_bytes(),
        expected_issuer_sha256=issuer_sha,
    )
    assert replayed.held_keys == (("INV-1", "USD", "1"),)
    assert replayed.preserved_keys == (("INV-2", "USD", "1"),)


def test_nonfinite_psi_inputs_are_rejected(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    _write_csv(target, "invoice_id,currency,revision,amount\nINV-1,USD,1,10.00\n")
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,10.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    auth = state / "auth.json"
    auth.write_text(
        json.dumps(
            {
                "version": "invoice_evidence_v2",
                "authorization_id": "inf-scores",
                "target": str(target.resolve()),
                "source": str(issuer.resolve()),
                "source_sha256": issuer_sha,
                "issuer": "billing",
                "edition": "2026-12-r1",
                "reference_scores": [float("inf")],
                "live_scores": [0.2],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="finite"):
        InvoiceEvidenceAuthorization.load(auth, state_root=state)


def test_fx_convert_dated_writes_delivered_currency(tmp_path: Path) -> None:
    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    before_bytes = b"invoice_id,currency,revision,amount\nINV-1,EUR,1,100.00\n"
    target.write_bytes(before_bytes)
    issuer_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,110.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    fx_rule = GuardedRule(
        rule_id="eur-usd",
        template="fx_convert_dated",
        target_column="amount",
        scope_predicate={"currency": "EUR"},
        parameters={
            "from_currency": "EUR",
            "to_currency": "USD",
            "rate": "1.10",
            "effective_cutoff": "2026-12-31",
        },
        evidence_id="fx-notice-1",
        calibration_digest="c" * 64,
        expires_edition="2026-12-r9",
        status="active",
    )
    policy = InvoiceEvidenceAuthorization(
        authorization_id="fx-close",
        target=str(target.resolve()),
        source=str(issuer.resolve()),
        source_sha256=issuer_sha,
        issuer="billing",
        edition="2026-12-r1",
        currency="USD",
        active_rules=(fx_rule,),
    )
    receipt = reconcile_invoice_evidence(policy, state_root=state, mode="apply")
    assert receipt.status == "applied"
    delivered = target.read_bytes()
    assert delivered == b"invoice_id,currency,revision,amount\nINV-1,USD,1,110.00\n"
    assert b"EUR" not in delivered
    assert receipt.digest is not None

    replayed = verify_invoice_evidence_proof(
        receipt.model_dump_json().encode(),
        before=before_bytes,
        result=delivered,
        issuer_export=issuer.read_bytes(),
        expected_issuer_sha256=issuer_sha,
    )
    assert replayed.repaired_keys == (("INV-1", "USD", "1"),)

    undo = CliRunner().invoke(app, ["undo-batch", receipt.digest, "--state-root", str(state)])
    assert undo.exit_code == 0, undo.output
    assert target.read_bytes() == before_bytes

    stale_currency = b"invoice_id,currency,revision,amount\nINV-1,EUR,1,110.00\n"
    tampered = json.loads(receipt.model_dump_json())
    tampered["proof"]["result_sha256"] = _sha(stale_currency)
    tampered["result_sha256"] = _sha(stale_currency)
    with pytest.raises(ValueError, match="differ"):
        verify_invoice_evidence_proof(
            json.dumps(tampered).encode(),
            before=before_bytes,
            result=stale_currency,
            issuer_export=issuer.read_bytes(),
            expected_issuer_sha256=issuer_sha,
        )


def test_invoice_proof_import_does_not_load_pandas() -> None:
    import subprocess
    import sys

    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, dataforge.invoice_proof; assert 'pandas' not in sys.modules",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert probe.returncode == 0, probe.stderr


def test_authorization_load_accepts_json_arrays_and_rejects_duplicate_keys(tmp_path: Path) -> None:
    import json

    import pytest

    state = tmp_path / "operator"
    state.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    target = work / "invoices.csv"
    issuer = state / "issuer.csv"
    supp = state / "supp.csv"
    _write_csv(target, "invoice_id,currency,revision,amount\nINV-1,USD,1,10.00\n")
    i_sha = _write_csv(
        issuer,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-1,USD,1,10.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    s_sha = _write_csv(
        supp,
        "invoice_id,currency,revision,amount,issuer,edition,amount_basis\n"
        "INV-2,USD,1,20.00,billing,2026-12-r1,gross_total_usd_major\n",
    )
    auth = state / "auth.json"
    auth.write_text(
        json.dumps(
            {
                "version": "invoice_evidence_v2",
                "authorization_id": "json-array-test",
                "target": str(target.resolve()),
                "source": str(issuer.resolve()),
                "source_sha256": i_sha,
                "issuer": "billing",
                "edition": "2026-12-r1",
                "budget": 1,
                "supplemental_pages": [
                    {
                        "page_id": "s1",
                        "path": str(supp.resolve()),
                        "sha256": s_sha,
                        "cost": 1,
                        "scope_keys": ["INV-2"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = InvoiceEvidenceAuthorization.load(auth, state_root=state)
    assert loaded.supplemental_pages[0].scope_keys == ("INV-2",)

    dup = state / "dup.json"
    dup.write_text(
        '{"version":"invoice_evidence_v2","version":"invoice_evidence_v2"}', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="repeats"):
        InvoiceEvidenceAuthorization.load(dup, state_root=state)
