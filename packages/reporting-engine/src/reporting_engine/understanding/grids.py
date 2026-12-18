"""Read original rectangular tables. File names and header order are opaque."""

from __future__ import annotations

import base64
import csv
import io
import re
from typing import Any

from ..ports import Database, digest, require, wire


def intake(db: Database, rev: int, files: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    require(set(files) == set(formats) and 3 <= len(files[formats[0]]) <= 6, "missing medium")
    result = None
    for medium in formats:
        tables = {}
        for name, file in files[medium].items():
            if medium == "sql":
                grid = [
                    r
                    for (r,) in db.execute(
                        "SELECT cells FROM inputs WHERE rev=%s AND part=%s ORDER BY line",
                        (rev, name),
                    )
                ]
                require(digest(grid) == file, "changed table")
            elif medium == "csv":
                rows = csv.reader(io.StringIO(file, newline=""), strict=True)
                grid = [
                    [int(v) if re.fullmatch(r"0|-?[1-9][0-9]*", v) else v for v in row]
                    for row in rows
                ]
            elif medium == "xlsx":
                import openpyxl

                stream = io.BytesIO(base64.b64decode(file, validate=True))
                book = openpyxl.load_workbook(stream, read_only=True, keep_links=False)
                require(
                    book.sheetnames == [name] and book[name].sheet_state == "visible",
                    "unexpected sheets",
                )
                cells = list(book[name].rows)
                require(
                    all(c.data_type in ("s", "n") for row in cells for c in row), "active input"
                )
                grid = [[c.value for c in row] for row in cells]
                book.close()
            else:
                raise ValueError("unsupported format")
            require(
                grid and len(grid) <= 129 and all(2 <= len(row) <= 5 for row in grid), "table size"
            )
            tables[name] = grid
        require(result is None or wire(result) == wire(tables), "inconsistent editions")
        result = tables
    if result is None:
        raise ValueError("missing medium")
    return result
