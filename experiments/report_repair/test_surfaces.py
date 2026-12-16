"""Exercise actual engines and separately read each persisted representation."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import openpyxl
import psycopg
from discovery import Point
from rules import Block
from surfaces import (
    Line,
    book_read,
    book_save,
    book_structure,
    csv_read,
    csv_stage,
    csv_text,
    decode,
    init_db,
    recalc,
    sql_read,
    sql_save,
)

P = Point(115, 115, 2, 5, 1)
TARGET = Line(("item", "2026-07-08"), P, ("p", "open", "b"), "keep")
JUNE = Line(("weekly", "2026-06-24"), P, ("adjust",), "old", 1001, (4, 2, 2, 2))
JULY = replace(JUNE, key=("weekly", "2026-07-29"), expr=("total",))
OTHER = Line(("spare", "2026-07-08"), P, ("q",), "analyst")


class Formats(unittest.TestCase):
    def setUp(self):
        init_db()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_persisted(self):
        original = self.root / "original.csv"
        rows = (TARGET, JUNE, JULY, OTHER)
        want = {TARGET.key: 117, JUNE.key: 1003, JULY.key: 1004, OTHER.key: 115}
        original.write_bytes(csv_text({**want, TARGET.key: 122, JULY.key: 1003}))
        predecessor = original.read_bytes()
        for index, amount in enumerate((117, 121)):
            if index:
                rows = (replace(TARGET, point=Point(118, 115, 3, 5, 1)), *rows[1:])
                want[TARGET.key] = amount
            version = sql_save(rows)
            book = self.root / f"book{index}.xlsx"
            book_save(book, rows)
            recalc(book)
            results = [sql_read(version), book_read(book)]
            for result in results:
                self.assertEqual(result.rows, rows)
                self.assertEqual(result.values, want)
            staged = csv_stage(original, self.root, csv_read(original), want)
            self.assertEqual(csv_read(staged).values, want)
            self.assertEqual(original.read_bytes(), predecessor)
            print("CONSUMED", [r.version for r in results], csv_read(staged).version, want)

    def test_guards(self):
        with self.assertRaises(psycopg.errors.UniqueViolation):
            sql_save((TARGET, TARGET))
        with self.assertRaisesRegex(Block, "scope"):
            decode("SELECT 117", 0)
        book = self.root / "bad.xlsx"
        book_save(book, (TARGET,))
        for bad in (117, "=MIN(120,C2+E2)", "=C3+E2"):
            x = openpyxl.load_workbook(book)
            x.active["H2"] = bad
            x.save(book)
            x.close()
            with self.assertRaises(Block):
                book_structure(book)
        csv = self.root / "empty.csv"
        csv.write_bytes(b"series,period,value\nitem,2026-07-01,\n")
        with self.assertRaises(Block):
            csv_read(csv)
