"""Disclosed post-trial replay. No changes to the original scoring or actors."""

import csv
import io
import re
import sqlite3
import tempfile
from pathlib import Path
from zipfile import ZipFile

import openpyxl
import psycopg
from coordinator import Rights, locked, setup, sweep
from surfaces import init_db, recalc
from trial import REPORTS, demand, fingerprint, incident, population

ORIGINAL_SEAL = "8febf70bed76a4e8f6c7efc1aa2f4ccbf0413c17aa2a3a33881d842622f251b4"
SEED = "98b535f9a1fae4eaabc98fe070eea740"
BEFORE = {"2026-08-10": 79, "2026-08-28": 93, "2026-08-24": 111, "2026-08-05": 5}
FIRST = {**BEFORE, "2026-08-10": 74, "2026-08-28": 98}
NEXT = {**FIRST, "2026-08-10": 77, "2026-08-28": 97}


def cached(path: Path) -> dict:
    book = openpyxl.load_workbook(path, data_only=True)
    data = list(book.active.values)[1:]
    book.close()
    demand(len(data) == 4, "lost workbook rows")
    return {r[1]: r[7] for r in data}


def expressions(path: Path) -> tuple:
    book = openpyxl.load_workbook(path)
    rows = list(book.active.values)[1:]
    book.close()
    return tuple((r[1], r[7], r[8]) for r in rows)


def perturb(saved: Path) -> None:
    """Change only D and E of one real worksheet row, leaving cached values intact."""
    observed = cached(saved)
    demand(observed == FIRST, "original workbook")
    formulas = expressions(saved)
    book = openpyxl.load_workbook(saved)
    row, = (r for r in book.active.iter_rows(min_row=2) if r[1].value == "2026-08-10")
    changes = {"D": row[3].value + 4, "E": 3}
    difference = 4 + 3 - row[4].value
    number = row[0].row
    book.close()
    changed = saved.with_name("unrefreshed.xlsx")
    with ZipFile(saved) as archive, ZipFile(changed, "w") as copy:
        for member in archive.infolist():
            raw = archive.read(member)
            if member.filename == "xl/worksheets/sheet1.xml":
                for column, quantity in changes.items():
                    pattern = rb'(<c\b[^>]*\br="' + f"{column}{number}".encode() + rb'"[^>]*><v>)[^<]*(</v>)'
                    raw, count = re.subn(pattern, rb"\g<1>" + str(quantity).encode() + rb"\g<2>", raw)
                    demand(count == 1, "input address")
            copy.writestr(member, raw)
    demand(cached(changed) == FIRST and expressions(changed) == formulas, "cache control")
    expected = {**FIRST, "2026-08-10": 74 + difference}
    demand(cached(changed) != expected, "cached answer passed")
    recalc(changed)
    demand(cached(changed) == expected and expressions(changed) == formulas, "saved logic")
    demand(cached(saved) == FIRST, "original overwritten")
    print("SAVED", formulas, FIRST, expected)


def exhaust(query_id: str) -> None:
    """Evaluate the two persisted scalar projections on a PG-generated complete grid."""
    with psycopg.connect("user=observer") as db:
        db.execute("SET TRANSACTION READ ONLY")
        saved = db.execute("SELECT period,query FROM observations WHERE edition=%s "
                           "AND period IN ('2026-08-10','2026-08-28') ORDER BY period",
                           (query_id,)).fetchall()
        demand(len(saved) == 2, "query population")
        for period, sql in saved:
            expr, suffix = sql.removeprefix("SELECT ").split(" FROM observations ")
            demand(suffix == "WHERE edition=%s AND series=%s AND period=%s", "selection")
            # All symbols are from the verified synthetic, stored projection above.
            result = db.execute("""
                WITH grid AS (
                  SELECT x, p, x+5+p AS q, b, 5 AS a, included
                  FROM generate_series(0,200) x CROSS JOIN generate_series(0,3) p
                  CROSS JOIN generate_series(0,3) b CROSS JOIN generate_series(0,1) included
                )
                SELECT count(*),count(*) FILTER (WHERE (""" + expr + """)
                  IS DISTINCT FROM x + b + 5 * (1-included)) FROM grid""").fetchone()
            demand(result == (6432, 0), "SQL stored expression")
            print("GRID", period, expr, result)


def imported(data: bytes) -> dict:
    rows = list(csv.DictReader(io.StringIO(data.decode())))
    demand(len(rows) == 4 and all(r["series"] == ("spare" if r["period"] == "2026-08-05"
                                               else "current") for r in rows), "file keys")
    return {r["period"]: int(r["value"]) for r in rows}


def dashboard(path: Path) -> tuple:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        row, = db.execute("SELECT generation,payload FROM heads JOIN accepted ON slot=generation "
                          "WHERE name='dashboard' AND revision=1").fetchall()
    return row[0], imported(row[1])


def observe(folder: Path, history: list) -> None:
    initial, older, newer = history
    for item, expected in zip(history, (BEFORE, FIRST, NEXT), strict=True):
        demand(imported(Path(item["file"]).read_bytes()) == expected, "export")
        demand(cached(Path(item["sheet"])) == expected, "workbook")
    perturb(Path(older["sheet"]))
    exhaust(older["query"])
    dbfile = folder / "extra.db"
    setup(dbfile, initial["query"], initial["file"])
    with locked(dbfile) as db:
        for slot, entry in ((0, older), (5, newer)):
            db.execute("INSERT INTO obligations VALUES(?,1,'required',?)",
                       (slot, Path(entry["file"]).read_bytes()))
        db.execute("INSERT INTO accepted SELECT slot,revision,source,6 FROM obligations WHERE slot=5")
    demand(dashboard(dbfile) == (5, NEXT), "initial dashboard")
    demand(sweep(dbfile, 6, Rights(), "restart") == {(0, 1): "recovered late", (5, 1): "verified"},
           "restart")
    demand(sweep(dbfile, 7, Rights(), "retry") == {(0, 1): "verified late", (5, 1): "verified"},
           "retry")
    demand(dashboard(dbfile) == (5, NEXT), "dashboard content")
    with locked(dbfile) as db:
        old, = db.execute("SELECT payload FROM accepted WHERE slot=0").fetchall()
        demand(imported(old[0]) == FIRST, "historical content")
        demand(db.execute("SELECT count(*) FROM log WHERE kind='execution'").fetchone() == (1,),
               "executions")
    print("DASHBOARD", dashboard(dbfile), "ARCHIVE", imported(old[0]))


if __name__ == "__main__":
    demand(fingerprint() == ORIGINAL_SEAL, "frozen inputs")
    print("REPLAY", ORIGINAL_SEAL, SEED)
    init_db()
    for arm in ("search", "native"):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            result = incident(workspace, REPORTS, arm, population(SEED))
            observe(workspace, result["switches"])
            print("AUDITED", arm)
