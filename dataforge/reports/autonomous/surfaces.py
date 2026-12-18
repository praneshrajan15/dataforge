"""Read bounded source layouts and create immutable, independently readable editions."""

from __future__ import annotations

import base64
import csv
import io
import re
import subprocess
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
import sqlglot
from openpyxl.utils import get_column_letter
from psycopg import Connection
from sqlglot import exp

from ..contract import Cell, Contract, Rule
from ..stage import digest, restore, stage
from .catalog import require, roles, table, unpack
from .language import Program

Json = dict[str, Any]
DB = Connection[tuple[Any, ...]]
Amounts = dict[str, int]
Fields = dict[str, str]
Entries = dict[str, list[Any]]


def pack(data: bytes) -> str:
    return base64.b64encode(data).decode()


def csv_bytes(values: Amounts, day: str) -> bytes:
    return (
        "series,period,value\n" + "".join(f"{key},{day},{v}\n" for key, v in values.items())
    ).encode()


def csv_result(original: bytes, day: str, approved: Amounts, issued: Amounts) -> str:
    before = csv_bytes(issued, day)
    changes = {k: v for k, v in approved.items() if v != issued[k]}
    if not changes:
        return pack(before)
    contract = Contract(
        version=1,
        feed="payable",
        issuer="owner",
        basis="integer",
        edition=digest(original),
        max_edits=len(changes),
        roster=tuple(
            Cell(
                series=k,
                period=date.fromisoformat(day),
                issued=v,
                rule=Rule(op="replace", source=k) if k in changes else None,
            )
            for k, v in issued.items()
        ),
    )
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        candidate = stage(scratch, contract, before, csv_bytes(changes, day))
        require(restore(scratch, candidate.txn) == before, "restorable CSV")
        return pack(candidate.body)


def csv_input(body: str, day: str) -> tuple[Amounts, Fields]:
    binding, records = table(body, ("id", "period", "value"), day)
    require(
        len({r["id"] for r in records}) == len(records)
        and all(re.fullmatch("0|[1-9][0-9]{0,5}", r["value"]) for r in records),
        "unique canonical CSV input",
    )
    return {r["id"]: int(r["value"]) for r in records}, binding


def sql_input(source: Json, day: str) -> tuple[Amounts, Fields]:
    """Admit a parsed query by structural equality with a closed projection.
    The supplied SQL is evidence only and is never executed.
    """
    statements = sqlglot.parse(source["query"], read="postgres")
    require(len(statements) == 1 and isinstance(statements[0], exp.Select), "single SELECT")
    q = statements[0]
    if q is None:
        raise ValueError("Empty SQL query")
    names = {c.name for c in q.find_all(exp.Column)}
    binding = roles(names)
    require(
        set(binding) == {"id", "period", "base", "reserve", "credit", "event", "manual"},
        "SQL dependency vocabulary",
    )
    k, d, a, b, c, e, m = (
        binding[x] for x in ("id", "period", "base", "reserve", "credit", "event", "manual")
    )
    allowed = (
        f"SELECT p.{k}, SUM(p.{a}){{reserve}}+t.{c}+t.{m} AS result "
        f"FROM parts p JOIN terms t ON p.{k}=t.{k} AND p.{d}=t.{d} AND p.{e}=t.{e} "
        f"WHERE p.{d}='{day}' GROUP BY p.{k},t.{b},t.{c},t.{m}"
    )
    options = [
        sqlglot.parse_one(allowed.format(reserve=r), read="postgres") for r in ("", f"-t.{b}")
    ]
    require(q in options, "authorized SQL join, period filter and aggregation")
    issued = {}
    for key, raw, reserve, credit, manual in source["data"]:
        require(
            key not in issued and all(type(v) is int for v in (raw, reserve, credit, manual)),
            "typed SQL key",
        )
        issued[key] = raw - options.index(q) * reserve + credit + manual
    return issued, binding


def sql_result(program: Program, rows: Entries, day: str, events: Fields) -> str:
    # Data passed to VALUES has already been range checked. Recheck identifiers
    # and typed constants here so no document text becomes SQL.
    require(date.fromisoformat(day).isoformat() == day, "ISO period")
    parts, terms = [], []
    for key, (values, reserve, credit, used, manual) in sorted(rows.items()):
        require(
            re.fullmatch("[a-z]{1,15}", key)
            and all(
                type(v) is int and 0 <= v <= 99999 for v in [*values, reserve, credit, used, manual]
            ),
            "bounded SQL literal",
        )
        voucher = events[key]
        require(re.fullmatch("[a-zA-Z0-9_]{1,48}", voucher), "safe event identity")
        for value in values:
            parts.append(f"('{key}','{day}','{voucher}',{value})")
        terms.append(f"('{key}','{day}','{voucher}',{reserve},{credit},{used},{manual})")
    formula = program.formula(
        "SUM(p.amount)::numeric", "t.reserve", "t.credit", "t.event_flag", "t.amendment"
    )
    return (
        f"WITH parts(id,period,event,amount) AS (VALUES {','.join(parts)}), "
        f"terms(id,period,event,reserve,credit,event_flag,amendment) AS (VALUES {','.join(terms)}) "
        f"SELECT p.id, ({formula})::bigint FROM parts p JOIN terms t USING(id,period,event) "
        f"WHERE p.period='{day}' GROUP BY p.id,t.reserve,t.credit,t.event_flag,t.amendment"
    )


def workbook(body: bytes) -> openpyxl.Workbook:
    with zipfile.ZipFile(io.BytesIO(body)) as zipfile_:
        files = zipfile_.infolist()
        require(
            len(files) < 64
            and sum(f.file_size for f in files) < 2**20
            and all(
                "externalLinks" not in f.filename and not f.filename.endswith(".bin") for f in files
            ),
            "bounded local workbook",
        )
    book = openpyxl.load_workbook(io.BytesIO(body), keep_links=False)
    require(
        len(book.sheetnames) == 2
        and not book.defined_names
        and all(
            s.max_row <= 257
            and s.max_column <= 12
            and s.sheet_state == "visible"
            and re.fullmatch("[A-Za-z]+", s.title)
            for s in book
        ),
        "plain two-sheet book",
    )
    return book


def _heading(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("Expected a nonempty workbook label")
    return value


def book_input(raw: bytes, day: str) -> tuple[Amounts, Json]:
    book = workbook(raw)
    source, target = book.worksheets
    names = [_heading(c.value) for c in source[1]]
    binding = roles(names)
    require(
        set(binding) == {"id", "period", "base", "reserve", "credit", "used", "manual"}
        and target.max_column == 2
        and source.max_row == target.max_row
        and roles([_heading(c.value) for c in target[1]]).keys() == {"id", "value"},
        "complete sheet structure",
    )
    index = {role: names.index(label) + 1 for role, label in binding.items()}
    issued, originals = {}, {}
    for i in range(2, source.max_row + 1):
        data: Json = {k: source.cell(i, j).value for k, j in index.items()}
        key = _heading(data["id"])
        require(
            key == target.cell(i, 1).value
            and data["period"] == day
            and key not in issued
            and all(type(data[k]) is int for k in ("base", "reserve", "credit", "manual", "used")),
            "unique aligned sheet record",
        )
        ref = {k: source.title + "!" + get_column_letter(j) + str(i) for k, j in index.items()}
        formula = _heading(target.cell(i, 2).value)
        options = [
            "=" + ref["base"] + term + "+" + ref["credit"] + "+" + ref["manual"]
            for term in ("", "-" + ref["reserve"])
        ]
        require(formula in options, "recognizable original references and analyst term")
        issued[key] = (
            data["base"]
            - options.index(formula) * data["reserve"]
            + data["credit"]
            + data["manual"]
        )
        originals[key] = data["manual"]
    return issued, {"sheet": source.title, "columns": binding, "manual": originals}


def book_result(raw: bytes, program: Program, rows: Entries, approved: Amounts, day: str) -> str:
    _, graph = book_input(raw, day)
    old = workbook(raw)
    # Rebuild the supported two tables without copying external objects or macros.
    book = openpyxl.Workbook()
    source = book.worksheets[0]
    source.title = old.worksheets[0].title
    target = book.create_sheet(old.worksheets[1].title)
    names = [_heading(c.value) for c in old.worksheets[0][1]]
    if program.adjust == "closed":
        names[names.index(graph["columns"]["used"])] = "pending"
        graph["columns"]["used"] = "pending"
    source.append(names)
    target.append([c.value for c in old.worksheets[1][1]])
    index = {role: names.index(label) + 1 for role, label in graph["columns"].items()}
    formulas = {}
    for i in range(2, old.worksheets[0].max_row + 1):
        key = _heading(old.worksheets[1].cell(i, 1).value)
        amounts, reserve, credit, used, manual = rows[key]
        require(manual == graph["manual"][key], "preserve analyst override")
        values = {
            "id": key,
            "period": day,
            "base": sum(amounts),
            "reserve": reserve,
            "credit": credit,
            "used": used,
            "manual": manual,
        }
        for role, j in index.items():
            source.cell(i, j, values[role])
        refs = [
            source.title + "!" + get_column_letter(index[k]) + str(i)
            for k in ("base", "reserve", "credit", "used", "manual")
        ]
        formulas[key] = "=" + program.formula(*refs)
        target.append([key, formulas[key]])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "edition.xlsx"
        book.save(path)
        subprocess.run(
            ["/usr/bin/python3", str(Path(__file__).with_name("calculate.py")), str(path)],
            check=True,
            timeout=55,
        )
        saved = openpyxl.load_workbook(path)
        require(
            {
                k: _heading(f).replace("'", "").replace("$", "")
                for k, f in list(saved.worksheets[1].values)[1:]
            }
            == formulas,
            "saved cross-sheet references",
        )
        data = path.read_bytes()
        require(read_book(data) == approved, "recalculated workbook values")
        return pack(data)


def read_book(data: bytes) -> Amounts:
    book = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    pairs: list[tuple[Any, ...]] = list(book.worksheets[1].values)[1:]
    require(len(dict(pairs)) == len(pairs), "unique workbook output")
    return dict(pairs)


def read_result(conn: DB, kind: str, payload: str, day: str) -> Amounts:
    if kind == "sql":
        pairs = conn.execute(payload).fetchall()
    elif kind == "xlsx":
        return read_book(unpack(payload))
    else:
        records = csv.DictReader(io.StringIO(unpack(payload).decode()))
        pairs = []
        for row in records:
            require(row["period"] == day, "CSV edition")
            pairs.append((row["series"], int(row["value"])))
    require(len(pairs) == len(dict(pairs)) > 0, "unique nonempty readback")
    return dict(pairs)
