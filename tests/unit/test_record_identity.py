"""Declared business keys must travel with repair targeting.

Row index remains the physical write address. When the operator declares
``primary_key_columns``, a persisted row-only proposal must not silently
retarget after the file is reordered.
"""

from __future__ import annotations

from pathlib import Path

from dataforge.detectors.base import AcceptedValues, Schema
from dataforge.engine.repair import (
    ExternalFix,
    RepairPipelineRequest,
    VerifyAndApplyRequest,
    run_repair_pipeline,
    verify_and_apply,
)
from dataforge.repairers.base import ProposedFix
from dataforge.stores.base import TableStoreError
from dataforge.stores.duckdb import DuckDBStore
from dataforge.stores.repair import run_table_store_verify_and_apply
from dataforge.table import read_csv
from dataforge.transactions.txn import CellFix

_KEYED_SCHEMA = Schema(
    columns={"id": "str", "city": "str"},
    primary_key_columns=frozenset({"id"}),
    accepted_values=(AcceptedValues(column="city", values=("boston", "chicago", "seattle")),),
)
_UNKEYED_SCHEMA = Schema(
    columns={"id": "str", "city": "str"},
    accepted_values=(AcceptedValues(column="city", values=("boston", "chicago", "seattle")),),
)


def _write(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


def test_reordered_file_cannot_silently_retarget_row_only_repair(tmp_path: Path) -> None:
    """A tempting row-0 rewrite after reorder must not land on a different record.

    Original row 0 is id ``001`` with dirty city ``bostonn``. After reorder, row 0
    is id ``002`` with the same dirty city. An old-value match on row 0 would
    repair the wrong record.
    """
    source = _write(
        tmp_path / "cities.csv",
        "id,city\n001,bostonn\n002,chicago\n",
    )
    preview = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    row=0,
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="dry_run",
            schema=_KEYED_SCHEMA,
            confirm_escalations=True,
        )
    )
    source.write_text("id,city\n002,bostonn\n001,chicago\n", encoding="utf-8")
    before = source.read_bytes()

    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    row=0,
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="apply",
            schema=_KEYED_SCHEMA,
            confirm_escalations=True,
        )
    )

    table = read_csv(source)
    assert source.read_bytes() == before
    assert result.receipt.applied is False
    assert table.cell(0, "id") == "002"
    assert table.cell(0, "city") == "bostonn"
    assert table.cell(1, "id") == "001"
    assert table.cell(1, "city") == "chicago"
    assert preview.receipt.applied is False
    assert "invalid_target" in {item.review_reason for item in preview.receipt.suggested_fixes}
    assert "invalid_target" in {item.review_reason for item in result.receipt.suggested_fixes}
    assert any(
        "declared business key" in item.verifier_reason for item in result.receipt.suggested_fixes
    )


def test_declared_key_where_follows_the_named_record_after_reorder(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "cities.csv",
        "id,city\n001,bostonn\n002,chicago\n",
    )
    source.write_text("id,city\n002,chicago\n001,bostonn\n", encoding="utf-8")

    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    where={"id": "001"},
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="apply",
            schema=_KEYED_SCHEMA,
            confirm_escalations=True,
        )
    )

    table = read_csv(source)
    assert result.receipt.applied is True
    assert table.cell(0, "id") == "002"
    assert table.cell(0, "city") == "chicago"
    assert table.cell(1, "id") == "001"
    assert table.cell(1, "city") == "boston"
    applied = result.receipt.applied_fixes[0]
    assert applied.row == 1
    assert applied.record_key == {"id": "001"}


def test_leading_zero_keys_are_not_equal_to_unpadded_ids(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "cities.csv",
        "id,city\n001,bostonn\n1,chicago\n",
    )
    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    where={"id": "001"},
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="apply",
            schema=_KEYED_SCHEMA,
            confirm_escalations=True,
        )
    )
    table = read_csv(source)
    assert result.receipt.applied is True
    assert table.cell(0, "city") == "boston"
    assert table.cell(1, "id") == "1"
    assert table.cell(1, "city") == "chicago"
    assert result.receipt.applied_fixes[0].record_key == {"id": "001"}


def test_row_only_targeting_still_works_without_a_declared_key(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "cities.csv",
        "id,city\n001,bostonn\n002,chicago\n",
    )
    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    row=0,
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="apply",
            schema=_UNKEYED_SCHEMA,
            confirm_escalations=True,
        )
    )
    assert result.receipt.applied is True
    assert read_csv(source).cell(0, "city") == "boston"


def test_unique_columns_alone_do_not_require_a_business_key(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "cities.csv",
        "id,city\n001,bostonn\n002,chicago\n",
    )
    schema = Schema(
        columns={"id": "str", "city": "str"},
        unique_columns=frozenset({"id"}),
        accepted_values=(AcceptedValues(column="city", values=("boston", "chicago", "seattle")),),
    )
    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    row=0,
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="apply",
            schema=schema,
            confirm_escalations=True,
        )
    )
    assert result.receipt.applied is True
    assert read_csv(source).cell(0, "city") == "boston"
    assert result.receipt.applied_fixes[0].record_key == {}


def test_internal_repair_records_declared_key_on_the_receipt(tmp_path: Path) -> None:
    from dataclasses import replace

    from tests.support.tables import build_premised_repairable_table

    table = build_premised_repairable_table(tmp_path / "premised.csv")
    assert table.schema is not None
    schema = replace(table.schema, primary_key_columns=frozenset({"id"}))
    result = run_repair_pipeline(
        RepairPipelineRequest(
            source_path=table.csv_path,
            mode="apply",
            schema=schema,
            confirm_escalations=True,
        )
    )
    assert result.receipt.applied is True
    applied = [fix for fix in result.receipt.applied_fixes if fix.column == "city"]
    assert applied
    assert applied[0].row == table.row
    assert applied[0].record_key == {"id": table.row_id}
    repaired = read_csv(table.csv_path)
    assert repaired.cell(table.row, "city") == "boston"
    assert repaired.cell(table.row, "id") == table.row_id


def test_unbindable_internal_repair_is_held_not_dropped(tmp_path: Path) -> None:
    from dataforge.detectors.base import FunctionalDependency

    source = tmp_path / "blank_key.csv"
    rows = ["id,state,city"] + [f"{i},MA,boston" for i in range(1, 10)] + [",MA,bostonn"]
    source.write_text("\n".join(rows) + "\n", encoding="utf-8")
    schema = Schema(
        columns={"id": "str", "state": "str", "city": "str"},
        primary_key_columns=frozenset({"id"}),
        functional_dependencies=(FunctionalDependency(determinant=("state",), dependent="city"),),
    )
    result = run_repair_pipeline(
        RepairPipelineRequest(
            source_path=source,
            mode="apply",
            schema=schema,
            confirm_escalations=True,
        )
    )
    assert result.receipt.applied is False
    assert source.read_text(encoding="utf-8").endswith(",MA,bostonn\n")
    held = [item for item in result.receipt.suggested_fixes if item.column == "city"]
    assert held
    assert held[0].review_reason == "invalid_target"
    assert "declared business key" in held[0].verifier_reason


def test_held_external_repair_records_declared_key(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "cities.csv",
        "id,city\n001,bostonn\n002,chicago\n",
    )
    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=source,
            fixes=[
                ExternalFix(
                    where={"id": "001"},
                    column="city",
                    new_value="boston",
                    expected_old_value="bostonn",
                )
            ],
            mode="dry_run",
            schema=_KEYED_SCHEMA,
            confirm_escalations=False,
        )
    )
    held = [item for item in result.receipt.suggested_fixes if item.column == "city"]
    assert held
    assert held[0].record_key == {"id": "001"}


def test_warehouse_plan_refuses_rebound_row_after_reorder(tmp_path: Path) -> None:
    import duckdb

    db_path = tmp_path / "warehouse.duckdb"
    with duckdb.connect(str(db_path)) as conn:
        conn.execute("CREATE TABLE items (sku VARCHAR, region VARCHAR)")
        conn.execute("INSERT INTO items VALUES ('S1', 'US-EAST'), ('S2', 'INVALID')")
    schema = Schema(
        columns={"sku": "str", "region": "str"},
        primary_key_columns=frozenset({"sku"}),
        accepted_values=(AcceptedValues(column="region", values=("US-EAST", "US-WEST")),),
    )
    store = DuckDBStore(
        database_path=db_path,
        relation="items",
        row_identity_columns=("sku",),
    )
    preview = run_table_store_verify_and_apply(
        store,
        [ExternalFix(where={"sku": "S2"}, column="region", new_value="US-WEST")],
        mode="dry_run",
        schema=schema,
        confirm_escalations=True,
    )
    assert preview.fixes
    assert preview.fixes[0].record_key == {"sku": "S2"}
    applied = run_table_store_verify_and_apply(
        store,
        [ExternalFix(where={"sku": "S2"}, column="region", new_value="US-WEST")],
        mode="apply",
        schema=schema,
        confirm_escalations=True,
        state_root=tmp_path,
    )
    assert applied.receipt.applied is True
    with duckdb.connect(str(db_path), read_only=True) as conn:
        written = conn.execute("SELECT region FROM items WHERE sku = 'S2'").fetchone()
    assert written == ("US-WEST",)
    with duckdb.connect(str(db_path)) as conn:
        conn.execute("DELETE FROM items")
        conn.execute("INSERT INTO items VALUES ('S1', 'US-EAST'), ('S2', 'INVALID')")
    verified = preview.fixes[0]
    proposed = ProposedFix(
        fix=CellFix(
            row=verified.row,
            column=verified.column,
            old_value=verified.old_value,
            new_value=verified.new_value,
            detector_id=verified.detector_id,
            operation=verified.operation,
            record_key=dict(verified.record_key),
        ),
        reason=verified.reason,
        confidence=verified.confidence,
        provenance=verified.provenance,
    )
    with duckdb.connect(str(db_path)) as conn:
        conn.execute("DELETE FROM items")
        conn.execute("INSERT INTO items VALUES ('S2', 'INVALID'), ('S1', 'US-EAST')")
    try:
        store.build_patch_plan([proposed], schema=schema, safety_verdict="allow")
    except TableStoreError as exc:
        assert "declared business key" in str(exc)
    else:
        raise AssertionError("reordered warehouse row was planned against a different record")
    with duckdb.connect(str(db_path), read_only=True) as conn:
        rows = conn.execute("SELECT sku, region FROM items ORDER BY sku").fetchall()
    assert rows == [("S1", "US-EAST"), ("S2", "INVALID")]
