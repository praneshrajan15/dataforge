"""Tests for the self-verifiable trust certificate."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from dataforge.calibration import AbstentionPolicy
from dataforge.certificate import reverify_certificate, verify_certificate
from dataforge.domain.vocabulary import (
    VERIFICATION_STRENGTH_HUMAN,
    verification_strength_for,
)
from dataforge.engine.repair import (
    RepairPipelineRequest,
    enforce_constraint_checkable_only,
    run_repair_pipeline,
)
from tests.support.tables import (
    build_premised_repairable_table,
    build_unpremised_shifted_table,
)


def _premised_csv(path: Path) -> object:
    """Write a table whose repair the product stands behind, and return its schema.

    Was ``_decimal_shift_csv``: eight clustered amounts with one 10x outlier, relying on
    ``decimal_shift`` auto-applying. It no longer does -- that detector infers its value
    from the shape of the column's own distribution and is held on every surface
    (``specs/SPEC_autoapply_decision.md`` rows 8-9).

    This file is about CERTIFICATES, and most of its tests need ``receipt.applied`` to be
    true before there is anything to certify. Two were failing outright; two more were
    passing while proving nothing, because with ``applied=False`` the verifier compares
    against ``source_sha256`` and never reads the ``post_sha256`` field the test forged.
    A declared functional dependency gives a real write to certify.
    """
    return build_premised_repairable_table(path).schema


def test_certificate_verifies_against_repaired_data(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    schema = _premised_csv(source)
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=source, mode="apply", schema=schema)
    )
    receipt = result.receipt.model_dump(mode="json")

    verification = verify_certificate(receipt, data_bytes=source.read_bytes())
    assert verification.ok, [c for c in verification.checks if not c.ok]
    # The applied set is deterministic -> proven, not a plausible LLM write.
    proven = {c.name: c.ok for c in verification.checks}
    assert proven["auto_apply_is_proven_deterministic"] is True
    assert proven["data_identity"] is True
    proven_detail = next(
        c.detail for c in verification.checks if c.name == "auto_apply_is_proven_deterministic"
    )
    assert VERIFICATION_STRENGTH_HUMAN["proven"] in proven_detail
    assert "true in the world" in proven_detail


def test_tampered_data_is_detected(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    schema = _premised_csv(source)
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=source, mode="apply", schema=schema)
    )
    receipt = result.receipt.model_dump(mode="json")

    tampered = source.read_bytes() + b"9\n"
    verification = verify_certificate(receipt, data_bytes=tampered)
    assert verification.ok is False
    assert any(c.name == "data_identity" and not c.ok for c in verification.checks)


def test_tampered_receipt_hash_is_detected(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    schema = _premised_csv(source)
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=source, mode="apply", schema=schema)
    )
    receipt = result.receipt.model_dump(mode="json")

    receipt["post_sha256"] = "0" * 64  # forge the recorded output hash
    verification = verify_certificate(receipt, data_bytes=source.read_bytes())
    assert verification.ok is False


def test_dry_run_certificate_verifies_against_source(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    schema = _premised_csv(source)
    original = source.read_bytes()
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=source, mode="dry_run", schema=schema)
    )
    receipt = result.receipt.model_dump(mode="json")

    assert source.read_bytes() == original  # dry run never mutates
    verification = verify_certificate(receipt, data_bytes=original)
    assert verification.ok, [c for c in verification.checks if not c.ok]


def test_llm_applied_is_flagged_not_proven() -> None:
    # A hand-built receipt describing a policy-permitted LLM auto-apply must be
    # reported honestly as NOT proven-deterministic.
    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "candidate_provenance": ["llm_live"],
    }
    verification = verify_certificate(receipt)
    assert verification.ok is False
    assert any(
        c.name == "auto_apply_is_proven_deterministic" and not c.ok for c in verification.checks
    )


def test_entity_consensus_applied_is_flagged_not_proven() -> None:
    """``entity_consensus`` is untrusted, so a certificate must not call it proven.

    Sibling-row agreement is evidence, not proof: a majority can be wrong. The engine
    lists it in ``_UNTRUSTED_PROVENANCE`` for exactly that reason. This certificate
    check is the artifact a third party reads, so if it omits the provenance the
    certificate says "proven" about a value nothing proved -- a truthfulness
    violation, which is the product claim itself.

    This is the same drift class that already shipped twice: once in the browser's
    ``LLM_PROVENANCE`` and once in ``REVIEW_REASON_COPY``. A hand-maintained copy of a
    closed vocabulary is a copy that will disagree.
    """
    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "candidate_provenance": ["entity_consensus"],
    }
    verification = verify_certificate(receipt)
    assert verification.ok is False, (
        "entity_consensus was accepted as proven-deterministic; the certificate "
        "overstates proof for an untrusted provenance"
    )
    assert any(
        c.name == "auto_apply_is_proven_deterministic" and not c.ok for c in verification.checks
    )


def test_unknown_provenance_fails_closed() -> None:
    """An unrecognised provenance must be treated as untrusted, not as trusted.

    Membership-testing against a hardcoded set of *untrusted* names fails OPEN: any
    provenance nobody thought of reads as deterministic. A trust artifact must fail
    closed, so the check is written against the known-trusted set instead.
    """
    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "candidate_provenance": ["some_future_corrector"],
    }
    verification = verify_certificate(receipt)
    assert verification.ok is False, (
        "an unknown provenance was accepted as proven; the check fails open"
    )


def test_missing_verification_strength_fails_closed() -> None:
    """A fix with an untrusted provenance and no strength must not read as proven.

    ``verification_strength`` is stamped late and is frequently absent, so a check
    that only rejects the explicit string ``plausibility_only`` treats every unstamped
    fix as proven. Strength must be derived from provenance when it is missing --
    the same reason ``enforce_proven_only`` computes it rather than reading it.
    """
    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "applied_fixes": [
            {
                "row": 0,
                "column": "city",
                "old_value": "x",
                "new_value": "y",
                "detector_id": "entity_consensus",
                "reason": "siblings agree",
                "confidence": 0.9,
                "provenance": "entity_consensus",
                "verification_strength": None,
            }
        ],
    }
    verification = verify_certificate(receipt)
    assert verification.ok is False, (
        "an unstamped untrusted fix was accepted as proven; the strength check fails open"
    )


def test_authority_is_credited_per_column_not_per_table() -> None:
    """An untrusted write is proven only on a column the schema actually covers.

    This is the 2026-08-09 defect made checkable from the certificate alone: accepting
    one ``column_type`` constraint on ``id`` once granted blanket authority, so an
    ``external`` garbage value on the unrelated column ``city`` was applied AND stamped
    ``proven``. A reader holding only the certificate could not have caught that,
    because the certificate never recorded which columns the authority covered.
    """
    base = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "authoritative_columns": ["id"],
    }
    fix = {
        "row": 0,
        "column": "city",
        "old_value": "Springfield",
        "new_value": "ZZZ_GARBAGE",
        "detector_id": "external",
        "reason": "agent proposed",
        "confidence": 0.99,
        "provenance": "external",
        "verification_strength": "proven",
    }

    off_authority = verify_certificate({**base, "applied_fixes": [fix]})
    assert off_authority.ok is False, (
        "an external write to a column outside the schema's authority was accepted "
        "as proven; authority is being read as table-level"
    )
    detail = next(
        c.detail for c in off_authority.checks if c.name == "auto_apply_is_proven_deterministic"
    )
    assert "city" in detail

    # The same fix on a covered column is genuinely proven -- the verification layer's
    # whole purpose -- and must still verify.
    on_authority = verify_certificate(
        {**base, "authoritative_columns": ["id", "city"], "applied_fixes": [fix]}
    )
    assert on_authority.ok, [c for c in on_authority.checks if not c.ok]


def test_an_honest_downgrade_in_the_receipt_is_respected() -> None:
    """A receipt that records ``plausibility_only`` must be believed, even over authority.

    Derivation is used to catch a receipt claiming MORE than it earned. It must never be
    used to upgrade a receipt that honestly claims LESS. The engine downgrades to
    plausibility_only for reasons a certificate reader cannot see -- a drift monitor
    firing, a policy withdrawal, a scope check refusing a calibration artifact -- and
    each of those is recorded rather than printed precisely so it travels with the data.

    Found by mutation: disabling the ``recorded == "plausibility_only"`` branch left
    every other test green, because in those fixtures derivation independently reached
    the same verdict. Here it does not: the column IS covered, so derivation alone would
    say ``proven``.
    """
    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "authoritative_columns": ["city"],
        "applied_fixes": [
            {
                "row": 0,
                "column": "city",
                "old_value": "x",
                "new_value": "y",
                "detector_id": "corrector",
                "reason": "llm proposed",
                "confidence": 0.9,
                "provenance": "llm_live",
                "verification_strength": "plausibility_only",
            }
        ],
    }
    verification = verify_certificate(receipt)
    assert verification.ok is False, (
        "a receipt honestly recording plausibility_only was upgraded to proven by "
        "derivation; the certificate must never claim more than the receipt"
    )
    detail = next(
        c.detail for c in verification.checks if c.name == "auto_apply_is_proven_deterministic"
    )
    assert "plausibility_only" in detail


# --- Deep re-verification (reverify_certificate) ------------------------------


def _permissive_policy() -> AbstentionPolicy:
    return AbstentionPolicy(
        target_precision=0.95,
        auto_apply_thresholds={"missing_value": 0.0},
        default_threshold=0.0,
    )


def test_reverify_re_derives_accept_for_deterministic_run(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    schema = _premised_csv(source)
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=source, mode="apply", schema=schema)
    )
    receipt = result.receipt.model_dump(mode="json")

    verification = reverify_certificate(receipt, data_bytes=source.read_bytes())
    assert verification.ok, [c for c in verification.checks if not c.ok]
    names = {c.name: c.ok for c in verification.checks}
    assert names["reverify_constraints_accept"] is True
    assert names["reverify_recorded_strength_truthful"] is True
    assert names["reverify_parse_integrity"] is True


def test_reverify_detects_tampered_data(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    schema = _premised_csv(source)
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=source, mode="apply", schema=schema)
    )
    receipt = result.receipt.model_dump(mode="json")

    tampered = source.read_bytes().replace(b"amount", b"amount") + b"55\n"
    verification = reverify_certificate(receipt, data_bytes=tampered)
    assert verification.ok is False  # base data_identity (post hash) mismatch


def test_reverify_catches_a_lying_strength_label() -> None:
    # A receipt that claims an unverified LLM value is "proven" (no schema) must
    # be rejected -- the certificate is not allowed to lie.
    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_path": "x.csv",
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "revert_command": "dataforge revert txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "candidate_provenance": ["llm_live"],
        "applied_fixes": [
            {
                "row": 0,
                "column": "city",
                "old_value": "",
                "new_value": "Atlantis",
                "detector_id": "missing_value",
                "provenance": "llm_live",
                "verification_strength": "proven",
            }
        ],
    }
    # Provide data that matches the forged post hash is impossible here; skip the
    # hash check by not passing data that must match, and assert the label lie is
    # caught. We craft data_bytes matching post_sha256 is not needed: the strength
    # check runs regardless.
    verification = reverify_certificate(receipt, data_bytes=b"city\nAtlantis\n")
    assert verification.ok is False
    assert any(
        c.name == "reverify_recorded_strength_truthful" and not c.ok for c in verification.checks
    )


def test_reverify_cross_checks_with_diverse_verifier_on_authoritative_schema() -> None:
    # With an authoritative schema, reverify re-derives ACCEPT using TWO
    # independently-written checkers (SMT + Direct) and records their agreement.
    from dataforge.verifier.schema import DomainBound, Schema

    receipt = {
        "schema_version": "repair_receipt_v1",
        "applied": True,
        "reversible": True,
        "source_path": "x.csv",
        "source_sha256": "a" * 64,
        "post_sha256": "b" * 64,
        "txn_id": "txn-x",
        "verifier_verdict": "accept",
        "safety_verdict": "allow",
        "candidate_provenance": ["deterministic"],
        "applied_fixes": [
            {
                "row": 0,
                "column": "amount",
                "old_value": "500",
                "new_value": "50",
                "detector_id": "decimal_shift",
                "provenance": "deterministic",
                "verification_strength": "proven",
            }
        ],
    }
    schema = Schema(
        columns={"amount": "int"},
        domain_bounds=(DomainBound(column="amount", min_value=0.0, max_value=100.0),),
    )
    verification = reverify_certificate(receipt, data_bytes=b"amount\n50\n20\n30\n", schema=schema)
    names = {c.name: c.ok for c in verification.checks}
    assert names["reverify_constraints_accept"] is True
    assert names["reverify_independent_agreement"] is True


def test_reverify_accepts_honest_unproven_optin(tmp_path: Path) -> None:
    # An LLM fill auto-applied via the explicit opt-in, recorded truthfully as
    # plausibility_only, must RE-VERIFY as valid: constraints re-derive ACCEPT and
    # the labels are truthful. Honest-unproven is a valid certificate.
    source = tmp_path / "data.csv"
    source.write_text(
        "id,city\n1,Boston\n2,Denver\n3,Austin\n4,Reno\n5,Miami\n6,Chicago\n7,Dallas\n8,\n",
        encoding="utf-8",
    )
    with patch("dataforge.repairers.llm_corrector.complete", _make_complete("Seattle")):
        result = run_repair_pipeline(
            RepairPipelineRequest(
                source_path=source,
                mode="apply",
                allow_llm=True,
                confirm_escalations=True,
                corrector_policy=_permissive_policy(),
                allow_unproven_autoapply=True,
            )
        )
    assert result.receipt.applied is True
    receipt = result.receipt.model_dump(mode="json")
    verification = reverify_certificate(receipt, data_bytes=source.read_bytes())
    assert verification.ok, [c for c in verification.checks if not c.ok]
    strengths = {f["verification_strength"] for f in receipt["applied_fixes"]}
    assert strengths == {"plausibility_only"}


def test_deterministic_fd_write_applies_and_receipt_does_not_claim_world_truth(
    tmp_path: Path,
) -> None:
    """F5: keep the write gates; receipts and certificates must not claim world truth.

    ``verification_strength_for`` still returns ``proven`` for every deterministic
    provenance. ``enforce_constraint_checkable_only`` still blocks distributional
    detectors. A declared FD write still lands. The receipt and certificate now say
    that ``proven`` means checkable against the stated premise.
    """
    assert (
        verification_strength_for("deterministic", authoritative_schema_present=False) == "proven"
    )
    assert callable(enforce_constraint_checkable_only)

    held = build_unpremised_shifted_table(tmp_path / "shifted.csv")
    held_before = held.csv_path.read_bytes()
    held_result = run_repair_pipeline(
        RepairPipelineRequest(source_path=held.csv_path, mode="apply", schema=held.schema)
    )
    assert held_result.receipt.applied is False
    assert held.csv_path.read_bytes() == held_before

    table = build_premised_repairable_table(tmp_path / "premised.csv")
    before = table.csv_path.read_bytes()
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=table.csv_path, mode="apply", schema=table.schema)
    )
    after = table.csv_path.read_bytes()

    assert result.receipt.applied is True
    assert after != before
    assert table.new_value in table.cell_line()
    assert result.receipt.applied_fixes
    assert result.receipt.applied_fixes[0].verification_strength == "proven"
    assert result.receipt.applied_fixes[0].detector_id == "fd_violation"

    receipt = result.receipt.model_dump(mode="json")
    receipt_text = str(receipt)
    assert VERIFICATION_STRENGTH_HUMAN["proven"] in result.receipt.limitations
    assert "correct by construction" not in receipt_text
    assert "true in the world" in VERIFICATION_STRENGTH_HUMAN["proven"]

    verification = verify_certificate(receipt, data_bytes=after)
    assert verification.ok, [c for c in verification.checks if not c.ok]
    proven_detail = next(
        c.detail for c in verification.checks if c.name == "auto_apply_is_proven_deterministic"
    )
    assert "checkable against the stated premise" in proven_detail
    assert "true in the world" in proven_detail
    assert "correct by construction" not in proven_detail


def _make_complete(value: str):  # noqa: ANN202
    async def _complete(messages: object, *, model: str, temperature: float) -> str:
        return value

    return _complete
