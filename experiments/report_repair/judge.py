"""Reference observations without candidate arithmetic, reason codes or writer labels."""

import csv
import json
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import openpyxl
import psycopg


class Fault(AssertionError):
    """An actual receipt or effect violates the independent contract."""


@dataclass(frozen=True)
class Observation:
    recipient: str
    edition: str
    values: tuple
    minute: int


def consume(name: str, location: str | Path, clock: int) -> Observation:
    """Read an actual file or select the persisted SQL calculation as the observer."""
    if name == "query":
        with psycopg.connect("user=observer") as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            entries = conn.execute(
                "SELECT series,period,query FROM observations WHERE edition=%s ORDER BY pos",
                (location,)).fetchall()
            rows = tuple((s, d, *conn.execute(q, (location, s, d)).fetchone())
                         for s, d, q in entries)
    elif name == "file":
        with Path(location).open(encoding="utf8", newline="") as stream:
            parser = csv.DictReader(stream)
            if parser.fieldnames != ["series", "period", "value"]:
                raise Fault("columns")
            rows = tuple((r["series"], r["period"], int(r["value"])) for r in parser)
    elif name == "sheet":
        book = openpyxl.load_workbook(location, read_only=True, data_only=True)
        rows = tuple((r[0], r[1], r[7]) for r in book["Approved"].iter_rows(
            min_row=2, values_only=True))
        book.close()
    else:
        raise Fault("reader")
    if name == "query":
        # PostgreSQL numeric ROUND returns Decimal. Refuse fractional or nonfinite results.
        rows = tuple((s, day, int(v) if isinstance(v, Decimal) and v.is_finite()
                      and v == v.to_integral_value() else v) for s, day, v in rows)
    if not rows or any(type(r[2]) is not int for r in rows):
        raise Fault("missing calculation")
    return Observation(name, Path(location).name, rows, clock)


def assess(history: list[Observation], due: dict, deadline: int) -> int:
    """Compare exact membership and every intermediate result separately."""
    if not due or Counter(o.recipient for o in history) != Counter(due.keys()):
        raise Fault("reader membership")
    late = 0
    for item in history:
        version, expected = due[item.recipient]
        if item.edition != version:
            raise Fault("old edition")
        if item.values != expected:
            raise Fault("business keys")
        late += item.minute > deadline
    return late


def audit_switches(entries: list, wanted: list) -> None:
    if entries != wanted:
        raise Fault("write history")


class Register:
    """A pinned bundle with append-only committed generations in a disposable store."""

    def __init__(self, directory: Path, initial: dict):
        self.folder = directory / "register"
        self.folder.mkdir()
        self.insert(initial)

    def insert(self, locations: dict) -> None:
        sequence = len(list(self.folder.glob("*.json")))
        # A single exclusive create per generation. Only the harness writes the register.
        with (self.folder / f"{sequence:03}.json").open("x") as f:
            json.dump({k: str(v) for k, v in locations.items()}, f)

    def history(self) -> list:
        return [json.loads(p.read_text()) for p in sorted(self.folder.glob("*.json"))]

    def current(self) -> dict:
        return {k: (v if k == "query" else Path(v)) for k, v in self.history()[-1].items()}
