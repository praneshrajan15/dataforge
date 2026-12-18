"""Lossless reporting grids for CSV, XLSX and ordered JSONB rows."""

from __future__ import annotations

import base64
import csv
import io
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

_INPUT = ("table", "key", "value_or_site", "opened_or_state", "closed", "flag")
_OUTPUT = ("metric", "possible", "count", "nonnull", "exact")
_NOTE = ("Exact means one possible value and that value is non-null.",)


def _check(condition: object, error: str) -> None:
    if not condition:
        raise ValueError(error)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _formats(formats: list[str]) -> list[str]:
    _check(
        formats and len(set(formats)) == len(formats) and set(formats) <= {"csv", "xlsx", "sql"},
        "invalid media list",
    )
    return formats


def _inputs(x: dict[str, Any]) -> list[list[Any]]:
    live = x["live"]
    _check(set(live) == {"units", "parents", "edges", "end"}, "invalid live fields")
    _check(type(live["end"]) is int, "invalid period")
    rows = [["end", _json(live["end"])]]
    for key in sorted(x.keys() - {"live", "past"}):
        rows.append(["field", _json(key), _json(x[key])])
    for i, example in enumerate(x["past"]):
        rows.append(["past", str(i), _json(example)])
    for name, types in (
        ("units", (str, str, int, int, int)),
        ("parents", (str, int, str)),
        ("edges", (str, str)),
    ):
        seen = set()
        for row in live[name]:
            _check(type(row) is list and tuple(map(type, row)) == types, "invalid live row")
            identity = tuple(row) if name == "edges" else row[0]
            _check(identity not in seen, "duplicate live record")
            seen.add(identity)
            rows.append([name, *map(_json, row)])
    return rows


def _outputs(claims: dict[str, Any]) -> list[list[Any]]:
    rows = []
    for key, values in sorted(claims.items()):
        _check(re.fullmatch("[A-Za-z][A-Za-z0-9]*", key), "invalid metric")
        _check(
            type(values) is list
            and values
            and all(v is None or type(v) is int for v in values)
            and len(set(values)) == len(values),
            "invalid possibilities",
        )
        nonnull = len(values) - int(None in values)
        rows.append([key, _json(values), len(values), nonnull, int(len(values) == nonnull == 1)])
    _check(rows, "empty claims")
    return rows


def _formula(index: int) -> str:
    return f"=IF(C{index}=1,D{index},0)"


def _workbook(header: tuple[str, ...], rows: list[list[Any]]) -> str:
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.worksheets[0]
    sheet.title = "Reader"
    sheet.append(header)
    for i, row in enumerate(rows, 2):
        _check(all(len(str(v)) <= 32767 for v in row), "spreadsheet cell too long")
        sheet.append(row if header == _INPUT else [*row[:-1], _formula(i)])
    if header == _OUTPUT:
        book.create_sheet("Legend").append(_NOTE)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "report.xlsx"
        book.save(path)
        if header == _OUTPUT:
            # Only workbooks constructed here reach the office process.
            subprocess.run(
                ["/usr/bin/python3", str(Path(__file__).with_name("calculate.py")), str(path)],
                check=True,
                timeout=30,
            )
        return base64.b64encode(path.read_bytes()).decode("ascii")


def _write(formats: list[str], header: tuple[str, ...], rows: list[list[Any]]) -> dict[str, Any]:
    files: dict[str, Any] = {}
    for name in _formats(formats):
        if name == "csv":
            output = io.StringIO(newline="")
            csv.writer(output).writerows([header, *rows])
            files[name] = output.getvalue()
        elif name == "xlsx":
            files[name] = _workbook(header, rows)
        else:
            files[name] = rows
    return files


def _reread(body: str, header: tuple[str, ...]) -> list[list[Any]]:
    import openpyxl

    data = base64.b64decode(body, validate=True)
    book = openpyxl.load_workbook(io.BytesIO(data))
    expected = ["Reader", "Legend"] if header == _OUTPUT else ["Reader"]
    _check(
        book.sheetnames == expected and not getattr(book, "_external_links", True),
        "unexpected workbook",
    )
    sheet = book["Reader"]
    _check(sheet.sheet_state == "visible" and not sheet.merged_cells.ranges, "hidden layout")
    cells = list(sheet.rows)
    _check(tuple(c.value for c in cells[0]) == header, "unexpected columns")
    rows = []
    for i, row in enumerate(cells[1:], 2):
        if header == _OUTPUT:
            _check(row[-1].data_type == "f" and row[-1].value == _formula(i), "wrong formula")
            row = row[:-1]
        _check(all(c.data_type not in ("f", "e") for c in row), "unexpected calculation")
        values = [c.value for c in row]
        while values and values[-1] is None:
            values.pop()
        rows.append(values)
    if header == _OUTPUT:
        _check(list(book["Legend"].values) == [_NOTE], "wrong legend")
        cached = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        for output_row, actual in zip(rows, list(cached["Reader"].values)[1:], strict=True):
            _check(_json(output_row) == _json(actual[:-1]), "stale inputs")
            output_row.append(actual[-1])
    return rows


def _read(files: dict[str, Any], formats: list[str], header: tuple[str, ...]) -> list[list[Any]]:
    _check(set(files) == set(_formats(formats)), "unexpected media set")
    grids: list[list[list[Any]]] = []
    for name in formats:
        rows = files[name]
        if name == "csv":
            parsed = csv.reader(io.StringIO(rows, newline=""), strict=True)
            _check(tuple(next(parsed, ())) == header, "unexpected columns")
            rows = list(parsed)
            if header == _OUTPUT:
                for row in rows:
                    row[2:] = [json.loads(cell) for cell in row[2:]]
        elif name == "xlsx":
            rows = _reread(rows, header)
        _check(type(rows) is list and all(type(r) is list for r in rows), "invalid grid")
        grids.append(rows)
    _check(all(_json(g) == _json(grids[0]) for g in grids[1:]), "media disagree")
    return grids[0]


def source(x: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    """Encode one edition with a separate physical row for each live record."""
    return _write(formats, _INPUT, _inputs(x))


def intake(files: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    """Read the agreed edition, rejecting duplicate, reordered or lossy records."""
    rows = _read(files, formats, _INPUT)
    live: dict[str, Any] = {"units": [], "parents": [], "edges": []}
    x: dict[str, Any] = {"live": live, "past": []}
    for tag, *fields in rows:
        values = list(map(json.loads, fields))
        if tag == "field":
            key, value = values
            _check(type(key) is str and key not in x, "duplicate field")
            x[key] = value
        elif tag == "end":
            (live["end"],) = values
        elif tag == "past":
            _, example = values
            x["past"].append(example)
        else:
            _check(tag in ("units", "parents", "edges"), "unknown record")
            live[tag].append(values)
    _check(_inputs(x) == rows, "invalid edition grid")
    return x


def render(claims: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    """Produce recipient files, calculating spreadsheet exactness with LibreOffice."""
    return _write(formats, _OUTPUT, _outputs(claims))


def observe(files: dict[str, Any], formats: list[str]) -> dict[str, Any]:
    """Recover possible values after checking the formulas, caches and every medium."""
    rows = _read(files, formats, _OUTPUT)
    claims = {key: json.loads(values) for key, values, _, _, _ in rows}
    _check(_json(_outputs(claims)) == _json(rows), "invalid or stale report")
    return claims
