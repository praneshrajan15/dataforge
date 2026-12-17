"""Check the operator's verification, recovery and storage boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest

from dataforge import RepairPipelineRequest, Schema, run_repair_pipeline
from dataforge.attestation import verify_attestation
from dataforge.cli.emit import attest_result
from dataforge.verifier.schema import FunctionalDependency


def test_signature_stripping_rejected_when_pubkey_supplied(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    csv_path = tmp_path / "sig.csv"
    csv_path.write_text("id,zip,city\n1,10001,NYC\n2,10001,NYC\n3,10001,NYX\n", encoding="utf-8")
    schema = Schema(functional_dependencies=(FunctionalDependency(("zip",), "city"),))
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=csv_path, mode="apply", schema=schema)
    )
    emission = attest_result(result, source_path=csv_path, schema_path=None)
    bare_statement = emission["attestation"]
    pub_raw = Ed25519PrivateKey.generate().public_key().public_bytes_raw()

    ver = verify_attestation(
        bare_statement,
        data_bytes=csv_path.read_bytes(),
        public_key_raw=pub_raw,
    )
    assert not ver.ok
    assert [c.name for c in ver.failures] == ["signature"]
    assert [c.name for c in ver.checks] == ["signature"]


def test_malformed_pubkey_length_fails_closed_without_crashing(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from dataforge.attestation import sign_attestation

    csv_path = tmp_path / "sig2.csv"
    csv_path.write_text("id,zip,city\n1,10001,NYC\n2,10001,NYC\n3,10001,NYX\n", encoding="utf-8")
    schema = Schema(functional_dependencies=(FunctionalDependency(("zip",), "city"),))
    result = run_repair_pipeline(
        RepairPipelineRequest(source_path=csv_path, mode="apply", schema=schema)
    )
    statement = attest_result(result, source_path=csv_path, schema_path=None)["attestation"]
    envelope = sign_attestation(statement, private_key=Ed25519PrivateKey.generate())

    ver = verify_attestation(envelope, public_key_raw=b"too-short")
    assert not ver.ok
    assert [c.name for c in ver.failures] == ["signature"]


def test_witness_rejects_bool_negative_and_duplicate_counts() -> None:
    from dataforge.attestation import _check_witness

    def _pred(witness: dict[str, object]) -> dict[str, object]:
        return {"fixes": [{"row": 0, "column": "city", "witness": witness}]}

    base = {
        "group_size": 3,
        "support": 2,
        "value_digests": [["a" * 16, 2], ["b" * 16, 1]],
        "truncated": False,
        "new_value_digest": "a" * 16,
        "old_value_digest": "b" * 16,
    }
    assert all(c.ok for c in _check_witness(_pred(base)))

    # Boolean masquerading as int (True == 1 in Python)
    bool_w = {**base, "group_size": True, "support": True}
    assert not all(c.ok for c in _check_witness(_pred(bool_w)))

    # Negative count forging sum == group_size
    neg_w = {
        **base,
        "value_digests": [["a" * 16, 2], ["b" * 16, 2], ["c" * 16, -1]],
    }
    assert not all(c.ok for c in _check_witness(_pred(neg_w)))

    # Duplicate digest keys
    dup_w = {
        **base,
        "value_digests": [["a" * 16, 1], ["a" * 16, 2], ["b" * 16, 1]],
    }
    assert not all(c.ok for c in _check_witness(_pred(dup_w)))


def test_find_transaction_log_rejects_globs_and_traversal(tmp_path: Path) -> None:
    from dataforge import ExternalFix, VerifyAndApplyRequest, verify_and_apply
    from dataforge.transactions.log import (
        TransactionLogError,
        find_transaction_log,
        snapshot_path_for,
        transaction_log_path_for,
    )

    csv_path = tmp_path / "data.csv"
    csv_path.write_text("id,score\n1,10\n", encoding="utf-8")
    res = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=csv_path,
            fixes=[ExternalFix(row=0, column="score", new_value="20")],
            mode="apply",
            schema=Schema(columns={"score": "int"}),
            confirm_escalations=True,
        )
    )
    assert res.receipt.applied is True
    assert res.receipt.txn_id is not None

    for bad_id in ("*", "txn-*", "../escape", "a/b", "txn?1", "txn[0]", ".."):
        with pytest.raises(TransactionLogError, match="Invalid transaction identifier"):
            find_transaction_log(bad_id, search_root=tmp_path)
        for location in (snapshot_path_for, transaction_log_path_for):
            with pytest.raises(TransactionLogError, match="Invalid transaction identifier"):
                location(csv_path, bad_id)


def test_audit_detects_corrupted_snapshot_as_unrevertible(tmp_path: Path) -> None:
    from dataforge import (
        ExternalFix,
        TransactionAuditVerdict,
        VerifyAndApplyRequest,
        verify_and_apply,
        verify_transaction_log,
    )
    from dataforge.transactions.log import snapshot_path_for

    csv_path = tmp_path / "data.csv"
    csv_path.write_text("id,score\n1,10\n", encoding="utf-8")
    res = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=csv_path,
            fixes=[ExternalFix(row=0, column="score", new_value="20")],
            mode="apply",
            schema=Schema(columns={"score": "int"}),
            confirm_escalations=True,
        )
    )
    assert res.receipt.txn_id is not None
    snap = snapshot_path_for(csv_path, res.receipt.txn_id)
    snap.write_bytes(b"CORRUPTED SNAPSHOT BYTES")

    report = verify_transaction_log(res.receipt.txn_id, search_root=tmp_path)
    assert report.verdict == TransactionAuditVerdict.UNREVERTIBLE
    assert any("snapshot hash" in err.lower() for err in report.errors)


def test_sql_literal_rejects_nul_byte() -> None:
    from dataforge.stores.sql import sql_literal

    with pytest.raises(ValueError, match="NUL"):
        sql_literal("abc\x00def")


def test_duckdb_sql_null_repair_and_rollback_restores_sql_null(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    from dataforge import DuckDBStore, revert_transaction
    from dataforge.repairers.base import ProposedFix
    from dataforge.transactions.txn import CellFix

    db = tmp_path / "nulls.duckdb"
    with duckdb.connect(str(db)) as conn:
        conn.execute("CREATE TABLE items(id INTEGER, state VARCHAR, city VARCHAR)")
        conn.execute(
            "INSERT INTO items VALUES (1, 'MA', 'boston'), (2, 'MA', NULL), (3, 'NY', NULL)"
        )

    store = DuckDBStore(database_path=db, relation="items", row_identity_columns=("id",))
    schema = Schema(
        columns={"id": "int", "state": "str", "city": "str"},
        functional_dependencies=(FunctionalDependency(determinant=("state",), dependent="city"),),
    )
    fix = ProposedFix(
        fix=CellFix(
            row=1, column="city", old_value="", new_value="boston", detector_id="fd_violation"
        ),
        reason="repair NULL from FD",
        confidence=1.0,
        provenance="deterministic",
    )
    plan = store.build_patch_plan([fix], schema=schema, safety_verdict="allow")
    assert any("IS NULL" in sql for sql in plan.preflight_probes)
    assert any('SET "city" = NULL' in sql for sql in plan.rollback_sql)

    receipt = store.apply_patch_plan(plan)
    assert receipt.ok is True
    with duckdb.connect(str(db), read_only=True) as conn:
        assert conn.execute("SELECT city FROM items WHERE id = 2").fetchone() == ("boston",)

    # A protected NULL becoming empty text is a human edit, even with equal CSV rendering.
    from dataforge.transactions.revert import TransactionRevertError

    with duckdb.connect(str(db)) as conn:
        conn.execute("UPDATE items SET city = '' WHERE id = 3")
    assert receipt.txn_id
    with pytest.raises(TransactionRevertError, match="post-state"):
        revert_transaction(receipt.txn_id, search_root=tmp_path)
    with duckdb.connect(str(db)) as conn:
        assert conn.execute("SELECT city FROM items WHERE id = 3").fetchone() == ("",)
        conn.execute("UPDATE items SET city = NULL WHERE id = 3")

    revert_transaction(receipt.txn_id, search_root=tmp_path)
    with duckdb.connect(str(db), read_only=True) as conn:
        assert conn.execute("SELECT city FROM items WHERE id = 2").fetchone() == (None,)


def test_duckdb_refuses_row_identity_mutation_and_forged_sql(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    from dataforge import DuckDBStore, TableStoreError
    from dataforge.repairers.base import ProposedFix
    from dataforge.transactions.txn import CellFix

    db = tmp_path / "guarded.duckdb"
    with duckdb.connect(str(db)) as conn:
        conn.execute("CREATE TABLE items(id INTEGER, city VARCHAR)")
        conn.execute("INSERT INTO items VALUES (1, 'boston'), (2, 'bostonn')")

    store = DuckDBStore(database_path=db, relation="items", row_identity_columns=("id",))
    schema = Schema(columns={"id": "int", "city": "str"})

    # 1. Attempting to mutate row-identity column `id` produces non-applicable plan.
    id_fix = ProposedFix(
        fix=CellFix(row=0, column="id", old_value="1", new_value="99", detector_id="fd_violation"),
        reason="bad",
        confidence=1.0,
        provenance="deterministic",
    )
    bad_id_plan = store.build_patch_plan([id_fix], schema=schema, safety_verdict="allow")
    assert bad_id_plan.apply_supported is False
    with pytest.raises(TableStoreError):
        store.apply_patch_plan(bad_id_plan)

    # 2. A mismatched statement must be refused before execution.
    good_fix = ProposedFix(
        fix=CellFix(
            row=1,
            column="city",
            old_value="bostonn",
            new_value="boston",
            detector_id="fd_violation",
        ),
        reason="ok",
        confidence=1.0,
        provenance="deterministic",
    )
    valid_plan = store.build_patch_plan([good_fix], schema=schema, safety_verdict="allow")
    forged_plan = valid_plan.model_copy(update={"forward_sql": ("SELECT 1",)})
    with pytest.raises(TableStoreError, match="does not match synthesized SQL"):
        store.apply_patch_plan(forged_plan)

    # Table must still exist and be completely untouched!
    with duckdb.connect(str(db), read_only=True) as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone() == (2,)
