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
from dataforge.table import read_csv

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
