"""Declared business-key identity for repair targeting.

Row index remains the physical write address. When the operator declares
``primary_key_columns``, those values name the record so a reordered file
cannot silently retarget a repair. Mined uniqueness is not a business key
and does not confer this binding.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from dataforge.table import TableLike, cell_value, column_names, row_count
from dataforge.verifier.schema import Schema


def declared_business_key_columns(schema: Schema | None) -> tuple[str, ...]:
    """Return operator-declared primary-key columns in stable order.

    Only ``primary_key_columns`` from a declared schema count. Unique columns,
    inferred keys, and mined constraints do not name records for targeting.
    """
    if schema is None or not schema.primary_key_columns:
        return ()
    return tuple(sorted(schema.primary_key_columns))


def record_key_for_row(
    df: TableLike,
    row: int,
    key_columns: Sequence[str],
) -> dict[str, str] | None:
    """Return the declared key values at ``row``, or ``None`` if they cannot bind.

    Identifier spelling is preserved exactly. A missing column, out-of-range
    row, or blank key cannot name a record.
    """
    if not key_columns:
        return {}
    present = set(column_names(df))
    if any(column not in present for column in key_columns):
        return None
    if row < 0 or row >= row_count(df):
        return None
    recorded: dict[str, str] = {}
    for column in key_columns:
        value = cell_value(df, row, column)
        if value == "":
            return None
        recorded[column] = value
    return recorded


def record_key_matches_row(
    df: TableLike,
    row: int,
    record_key: Mapping[str, str],
) -> bool:
    """Return whether the physical row still carries the recorded key values."""
    if not record_key:
        return True
    current = record_key_for_row(df, row, tuple(record_key))
    return current == dict(record_key)


def where_covers_declared_key(
    where: Mapping[str, str] | None,
    key_columns: Sequence[str],
) -> bool:
    """Return whether an external selector names every declared key column."""
    if not key_columns:
        return True
    if not where:
        return False
    return set(key_columns).issubset(where)
