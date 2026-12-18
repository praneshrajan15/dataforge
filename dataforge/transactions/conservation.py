"""Verify a proposed CSV against the full sequence of original fields."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from typing import Protocol


class Edit(Protocol):
    @property
    def row(self) -> int | None: ...
    @property
    def column(self) -> str: ...
    @property
    def old_value(self) -> str: ...
    @property
    def new_value(self) -> str: ...


# The standard strict reader still accepts quote characters in unquoted fields.
_FIELD = re.compile(r'(?:"(?:[^"]|"")*"|[^,\r\n"]*)(?:,|\r\n|\n|\r|\Z)')


def records(payload: bytes) -> list[list[str]]:
    text = payload.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("NUL in CSV input.")
    cursor = 0
    while cursor < len(text):
        field = _FIELD.match(text, cursor)
        if field is None or field.end() == cursor:
            raise ValueError("Malformed CSV quoting.")
        cursor = field.end()
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as exc:
        raise ValueError("Malformed CSV record.") from exc
    if not rows or not rows[0] or any(not name.strip() for name in rows[0]):
        raise ValueError("A nonempty CSV header is required.")
    if len(set(rows[0])) != len(rows[0]) or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("CSV needs unique columns and records of equal width.")
    return rows


def check_csv(before: bytes, after: bytes, edits: Sequence[Edit]) -> None:
    expected = records(before)
    seen = set()
    for edit in edits:
        if edit.row is None or not 0 <= edit.row < len(expected) - 1:
            raise ValueError("Invalid target row.")
        index = expected[0].index(edit.column)
        if (edit.row, index) in seen or expected[edit.row + 1][index] != edit.old_value:
            raise ValueError("Repeated or stale cell.")
        seen.add((edit.row, index))
        expected[edit.row + 1][index] = edit.new_value
    if records(after) != expected:
        raise ValueError("CSV readback would change fields outside the proposed edits.")
