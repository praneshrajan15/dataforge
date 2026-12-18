"""Disposable format adapters. Only the narrow generated grammar can be executed."""

import csv
import hashlib
import io
import re
import subprocess
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import uuid4

import openpyxl
import psycopg
from discovery import Expr, Key, Point
from rules import Block

from dataforge.reports.contract import Cell, Contract, Rule
from dataforge.reports.stage import restore, stage

HEADER = ("series", "period", "p", "q", "b", "a", "included", "result", "note",
          "issued", "w1", "w2", "w3", "w4")
COLUMNS = "p,q,b,a,included"
QUERY = "SELECT {} FROM observations WHERE edition=%s AND series=%s AND period=%s"


@dataclass(frozen=True)
class Line:
    key: Key
    point: Point
    expr: Expr
    note: str
    issued: int = 0
    weeks: tuple = (0, 0, 0, 0)


@dataclass(frozen=True)
class Read:
    version: str
    rows: tuple[Line, ...]
    values: dict[Key, int]


def init_db() -> None:
    """Create append-only source editions with an observation role."""
    with psycopg.connect("") as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS observations(
              edition text, pos int, series text, period text, p int, q int, b int,
              a int, included int, note text, issued int, w1 int, w2 int, w3 int,
              w4 int, query text NOT NULL, PRIMARY KEY(edition,series,period),
              UNIQUE(edition,pos));
            GRANT SELECT ON observations TO observer;
        """)


def symbols(index: int) -> dict[str, str]:
    if index:
        out = dict(zip(("p", "q", "b", "a"), [f"{c}{index}" for c in "CDEF"]))
        out["open"] = f"IF(G{index}=1,0,F{index})"
        out["covered"] = f"IF(G{index}=1,F{index},0)"
        window = f"SUM(K{index}:N{index})"
        base = f"J{index}"
    else:
        out = {x: x for x in ("p", "q", "b", "a")}
        out["open"] = "(CASE WHEN included=1 THEN 0 ELSE a END)"
        out["covered"] = "(CASE WHEN included=1 THEN a ELSE 0 END)"
        window, base = "(w1+w2+w3+w4)", "issued"
    for policy in ("adjust", "total"):
        n = f"({window}+4*{base})" if policy == "total" else window
        # The ordinary rounding function only sees non-ties.
        if index:
            expr = f"IF(MOD(ABS({n}),4)=2,2*INT(({n}+4)/8),ROUND({n}/4,0))"
        else:
            expr = (f"(CASE WHEN MOD(ABS({n}),4)=2 THEN 2*FLOOR(({n}+4)/8.0) "
                    f"ELSE ROUND({n}/4.0,0) END)")
        out[policy] = expr if policy == "total" else base + "+" + expr
    return out


def render(expr: Expr, index: int) -> str:
    terms = symbols(index)
    parts = [("-" if term.startswith("-") else "+" if j else "") +
             terms[term.removeprefix("-")] for j, term in enumerate(expr)]
    return "=" + "".join(parts) if index else QUERY.format("".join(parts))


def decode(saved: str, index: int) -> Expr:
    """Parse actual saved terms, including exact references and key predicates."""
    if not isinstance(saved, str):
        raise Block("constant result")
    if index:
        if not saved.startswith("="):
            raise Block("constant result")
        text = saved[1:]
    else:
        left, right = QUERY.split("{}")
        if not saved.startswith(left) or not saved.endswith(right):
            raise Block("query scope")
        text = saved[len(left):-len(right)]
    matchers = sorted(symbols(index).items(), key=lambda item: -len(item[1]))
    out = []
    while text:
        sign = ""
        if out:
            if text[0] not in "+-":
                raise Block("unsupported operator")
            sign, text = ("-" if text[0] == "-" else ""), text[1:]
        for name, pattern in matchers:
            if text.startswith(pattern):
                out.append(sign + name)
                text = text[len(pattern):]
                break
        else:
            raise Block("unsupported formula")
    if not 1 <= len(out) <= 4:
        raise Block("expression length")
    return tuple(out)


def fields(row: Line, result: object) -> tuple:
    return (*row.key, *vars(row.point).values(), result, row.note, row.issued, *row.weeks)


def checked(rows: tuple, values: dict) -> None:
    if not rows or len(rows) != len(values) or any(
        not re.fullmatch(r"[a-z][a-z0-9_]*", k[0]) or date.fromisoformat(k[1]).isoformat() != k[1]
        or type(v) is not int or v < 0 for k, v in values.items()
    ):
        raise Block("reader population")


def sql_save(rows: tuple[Line, ...]) -> str:
    """Save a new stored parameterized calculation and its actual inputs."""
    version = uuid4().hex
    with psycopg.connect("") as db:
        for i, row in enumerate(rows):
            db.execute("INSERT INTO observations VALUES (" + ",".join(["%s"] * 16) + ")",
                       (version, i, *row.key, *vars(row.point).values(), row.note,
                        row.issued, *row.weeks, render(row.expr, 0)))
    return version


def sql_read(version: str) -> Read:
    """Reopen the stored query on a separate, SELECT-only transaction."""
    rows, values = [], {}
    with psycopg.connect("user=observer") as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if db.execute("SELECT has_table_privilege('observations','UPDATE')").fetchone()[0]:
            raise Block("reader privilege")
        for r in db.execute("SELECT * FROM observations WHERE edition=%s ORDER BY pos",
                            (version,)).fetchall():
            key = (r[2], r[3])
            expr = decode(r[-1], 0)
            rows.append(Line(key, Point(*r[4:9]), expr, r[9], r[10], r[11:15]))
            result = db.execute(r[-1], (version, *key)).fetchall()
            if len(result) != 1 or result[0][0] != int(result[0][0]):
                raise Block("join cardinality or precision")
            values[key] = int(result[0][0])
    checked(rows, values)
    return Read(version, tuple(rows), values)


def book_save(path: Path, rows: tuple[Line, ...], layout: str = "Approved") -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = layout
    sheet.append(HEADER)
    for i, row in enumerate(rows, 2):
        sheet.append(fields(row, render(row.expr, i)))
    book.save(path)
    book.close()


def book_structure(path: Path, layout: str = "Approved") -> tuple[Line, ...]:
    """Validate the entire small synthetic sheet before passing it to Calc."""
    with zipfile.ZipFile(path) as package:
        if any("externallinks" in n.lower() or n.endswith(".bin") or "connections" in n.lower()
               for n in package.namelist()):
            raise Block("external or binary content")
    book = openpyxl.load_workbook(path)
    sheet = book.active
    if (book.sheetnames != [layout] or sheet.sheet_state != "visible"
            or tuple(c.value for c in sheet[1]) != HEADER or book.defined_names
            or any(d.hidden for d in [*sheet.row_dimensions.values(), *sheet.column_dimensions.values()])):
        raise Block("template structure")
    rows = []
    for i, cells in enumerate(sheet.iter_rows(min_row=2), 2):
        if any(c.data_type == "f" for c in cells if c.column != 8):
            raise Block("unexpected dependency")
        r = [c.value for c in cells]
        if any(type(v) is not int for v in r[2:7] + r[9:]):
            raise Block("cell type")
        rows.append(Line((r[0], r[1]), Point(*r[2:7]), decode(r[7], i),
                         r[8], r[9], tuple(r[10:])))
    book.close()
    return tuple(rows)


def recalc(*paths: Path) -> None:
    for path in paths:
        book_structure(path)
    subprocess.run(["/usr/bin/python3", str(Path(__file__).with_name("calc.py")), *map(str, paths)],
                   check=True, timeout=55)


def book_read(path: Path) -> Read:
    rows = book_structure(path)
    saved = openpyxl.load_workbook(path, data_only=True)
    values = {row.key: saved.active.cell(i, 8).value for i, row in enumerate(rows, 2)}
    saved.close()
    checked(rows, values)
    return Read(digest(path), rows, values)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_text(values: dict) -> bytes:
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(HEADER[:2] + ("value",))
    for key, amount in values.items():
        writer.writerow((*key, amount))
    return stream.getvalue().encode()


def csv_read(path: Path) -> Read:
    with path.open(newline="", encoding="utf8") as f:
        reader = csv.reader(f, strict=True)
        if next(reader, None) != ["series", "period", "value"]:
            raise Block("CSV interface")
        records = list(reader)
    if any(len(r) != 3 or not re.fullmatch(r"0|[1-9][0-9]*", r[2]) for r in records):
        raise Block("incomplete numeric CSV")
    values = {(k, d): int(v) for k, d, v in records}
    checked(tuple(records), values)
    return Read(digest(path), (), values)


def csv_stage(path: Path, folder: Path, original: Read, desired: dict) -> Path:
    """Use the shared engine and exercise restoration on the disposable copy."""
    if digest(path) != original.version or list(desired) != list(original.values):
        raise Block("stale CSV or roster")
    changes = {k: v for k, v in desired.items() if original.values[k] != v}
    if not changes:
        return path
    policy = Contract(
        version=1, feed="example", issuer="owner", basis="integer", edition=original.version,
        max_edits=len(changes),
        roster=tuple(Cell(series=k, period=date.fromisoformat(d), issued=v,
                          rule=Rule(op="replace", source=k, rounding="exact")
                          if (k, d) in changes else None)
                     for (k, d), v in original.values.items()),
    )
    scratch = folder / uuid4().hex
    result = stage(scratch, policy, path.read_bytes(), csv_text(changes))
    if restore(scratch, result.txn) != path.read_bytes():
        raise Block("reversal")
    target = folder / (uuid4().hex + ".csv")
    target.write_bytes(result.body)
    return target
