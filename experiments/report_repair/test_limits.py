"""Receivers can reject a correct amount or retain an obsolete one."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import openpyxl
import psycopg
from discovery import Point
from judge import consume
from limits import Template, migrate, months, resume
from rules import Block
from surfaces import Line, book_save, csv_read, csv_text, digest


class Limits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_replacement(self):
        old, fresh, fake = [self.root / (n + ".xlsx") for n in ("old", "fresh", "fake")]
        item = Line(("a", "2026-07-11"), Point(115, 100, 2, 5, 1), ("p", "b"), "private note")
        book_save(old, (item,), "Retired")
        book_save(fresh, (replace(item, expr=("p", "open", "b"),
                                  point=Point(0, 0, 0, 5, 0), note="input"),))
        # Renaming alone cannot turn a retired workbook into a valid destination.
        renamed = openpyxl.load_workbook(old)
        renamed.active.title = "Approved"
        renamed.save(fake)
        renamed.close()
        permit = Template(digest(fresh), True, ("p", "q", "b", "a", "included"))
        original = digest(old)
        for template, grant in ((fake, permit), (fresh, replace(permit, migration=False)),
                                (fresh, replace(permit, fields=("p",)))):
            with self.assertRaises(Block):
                migrate(old, template, grant, self.root)
        migrated = migrate(old, fresh, permit, self.root)
        self.assertEqual(consume("sheet", migrated, 1).values, ((*item.key, 117),))
        self.assertEqual(digest(old), original)
        self.assertEqual(digest(fresh), permit.identity)

    def test_partial(self):
        self.assertEqual(months(), {1, 3, 5})
        keys = [("count", f"2026-{i:02}-01") for i in range(1, 7)]
        prior = self.root / "still-current.csv"
        prior.write_bytes(csv_text(dict.fromkeys(keys, 99)))
        version = digest(prior)
        known = dict(zip(keys[:-1], [120, 120, 120, 120, 117]))
        self.assertEqual(resume(prior, version, known, self.root, True), (100, prior, "exact June"))
        known[keys[4]] = 119
        self.assertEqual(resume(prior, version, known, self.root, True),
                         (None, prior, "June equals five?"))
        self.assertEqual(resume(prior, version, known, self.root, True, was_five=False),
                         (100, prior, "exact June"))
        self.assertEqual(consume("file", prior, 2).values[-1][-1], 99)
        with psycopg.connect("") as db:
            false_mean = db.execute("SELECT round(avg(v)) FROM unnest(%s::int[]) t(v)",
                                    ([*known.values(), None],)).fetchone()[0]
            self.assertEqual(false_mean, 120)
            db.execute("CREATE TEMP TABLE released (average int, comparison int)")
            db.execute("INSERT INTO released VALUES (%s,NULL)",
                       (resume(prior, version, known, self.root, True, was_five=False)[0],))
            self.assertEqual(db.execute("SELECT * FROM released").fetchone(), (100, None))
        for v, right in ((version, False), ("old", True)):
            with self.assertRaises(Block):
                resume(prior, v, known, self.root, right, frozenset("cd"))
        # Independent path with a later affirmative witness.
        avg, complete, missing = resume(prior, version, known, self.root, True, frozenset("cd"))
        self.assertEqual((avg, missing), (101, None))
        self.assertEqual(csv_read(complete).values, {**known, keys[-1]: 5})
        self.assertEqual(resume(complete, digest(complete), known, self.root, True,
                                frozenset("cd"))[1], complete)
        print("PARTIAL", 100, "unknown", "stale", 99, "recovered", avg, digest(complete))
