"""Durable recipient evidence, interruption and competing scheduler requests."""

import csv
import io
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier

import psycopg
from coordinator import (
    Rights,
    finish,
    heads,
    instants,
    locked,
    reconcile,
    recover,
    setup,
    start,
    sweep,
)
from discovery import Point
from judge import Fault, consume
from rules import Block
from surfaces import Line, csv_text, init_db, sql_save

from dataforge.reports.receiver import Reader, Receiver, Release

KEY = ("amount", "2026-07-01")
RIGHT = Rights()


def archive(path: Path, slot: int, revision: int) -> tuple:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        record = db.execute("SELECT payload,accepted_at FROM accepted WHERE slot=? AND revision=?",
                            (slot, revision)).fetchone()
    if not record:
        return ()
    reader = csv.DictReader(io.StringIO(record[0].decode()))
    return tuple((r["series"], r["period"], int(r["value"])) for r in reader), record[1]


def verify_pair(query, export):
    first, second = consume("query", query, 6), consume("file", export, 6)
    if first.values != second.values or second.values != ((*KEY, 1004),):
        raise Fault(f"mixed or stale: {first.values} vs {second.values}")


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "state.db"
        init_db()
        old = Line(KEY, Point(0, 0, 0, 5, 0), ("adjust",), "approved", 1001, (4, 2, 2, 2))
        self.original = self.root / "one.csv"
        self.original.write_bytes(csv_text({KEY: 1003}))
        self.revised = self.root / "two.csv"
        self.revised.write_bytes(csv_text({KEY: 1004}))
        self.before = sql_save((old,))
        self.new = sql_save((replace(old, expr=("total",)),)), str(self.revised)
        setup(self.path, self.before, str(self.original))
        with locked(self.path) as db:
            db.executemany("INSERT INTO obligations VALUES(?,1,'required',?)",
                           [(m, csv_text({KEY: 1004 + m})) for m in (0, 5, 10)])
            db.execute("INSERT INTO accepted VALUES(5,1,?,6)", (csv_text({KEY: 1009}),))

    def crash(self):
        start(self.path, RIGHT, self.new, -1)
        worker = subprocess.run([sys.executable, str(Path(__file__).with_name("coordinator.py")),
                                 str(self.path)], timeout=10, check=False)
        self.assertEqual(worker.returncode, 73)
        with locked(self.path) as db:
            current = heads(db)
            self.assertEqual(current["query"], (2, self.new[0]))
            self.assertEqual(current["file"][0], 1)
            self.assertEqual(current["independent"], (1, "intact"))
        with self.assertRaisesRegex(Block, "held"):
            reconcile(self.path, current["query"], current["file"], verify_pair)

    def test_interrupted(self):
        with locked(self.path) as db:
            original = heads(db)
        self.crash()
        self.assertEqual(finish(self.path, RIGHT, 6, verify_pair), "resumed")
        with locked(self.path) as db:
            current = heads(db)
        with self.assertRaisesRegex(Fault, "mixed"):
            verify_pair(original["query"][1], current["file"][1])
        for left, right in ((original["query"], current["file"]),
                            (original["query"], original["file"])):
            with self.assertRaisesRegex(Block, "obsolete"):
                reconcile(self.path, left, right, verify_pair)
        reconcile(self.path, current["query"], current["file"], verify_pair)
        with locked(self.path) as db:
            db.execute("INSERT INTO holds VALUES('join','maintenance')")
        self.assertEqual(finish(self.path, RIGHT, 7, verify_pair), "already released")
        self.assert_held()

    def assert_held(self):
        with locked(self.path) as db:
            self.assertEqual(db.execute("SELECT * FROM holds").fetchall(), [("join", "maintenance")])
            self.assertEqual(db.execute("SELECT count(*) FROM log WHERE kind='release'").fetchone(),
                             (1,))
            print("PAUSE", db.execute("SELECT * FROM log ORDER BY seq").fetchall())
        self.assertEqual(recover(self.path, 0, 1, 7, RIGHT, "ordinary"), "paused")

    def test_maintenance(self):
        self.crash()
        with locked(self.path) as db:
            db.execute("INSERT INTO holds VALUES('join','maintenance')")
        self.assertEqual(finish(self.path, RIGHT, 6, verify_pair), "held by operator")
        self.assert_held()

    def test_expiry(self):
        for right, known in ((replace(RIGHT, pause=False), True), (RIGHT, False),
                             (replace(RIGHT, job="other"), True), (replace(RIGHT, until=1), True)):
            with self.assertRaisesRegex(Block, "reserve"):
                start(self.path, right, self.new, -1, known)
        self.crash()
        for right, clock in ((replace(RIGHT, until=4), 5), (replace(RIGHT, until=50), 9),
                             (replace(RIGHT, release=False), 4)):
            with self.assertRaisesRegex(Block, "expired"):
                finish(self.path, right, clock, verify_pair)
        with locked(self.path) as db:
            db.execute("UPDATE heads SET location='analyst' WHERE name='file'")
        with self.assertRaisesRegex(Block, "changed"):
            finish(self.path, RIGHT, 6, verify_pair)
        with locked(self.path) as db:
            self.assertEqual(heads(db)["file"], (1, "analyst"))
            self.assertEqual(db.execute("SELECT actor FROM holds").fetchone(), ("op",))

    def test_archive(self):
        self.crash()
        finish(self.path, RIGHT, 6, verify_pair)
        with locked(self.path) as db:
            db.execute("INSERT INTO log(kind,ref) VALUES('job_success',0),('job_failure',5)")
        self.assertEqual(recover(self.path, 5, 1, 6, RIGHT, "scheduler"), "verified")
        self.assertEqual(archive(self.path, 5, 1), (((*KEY, 1009),), 6))
        barrier = Barrier(2)
        def race(worker):
            barrier.wait(timeout=10)
            if worker == "ordinary":
                return recover(self.path, 0, 1, 6, RIGHT, worker)
            discovered = sweep(self.path, 6, RIGHT, worker)
            self.assertEqual(discovered[(5, 1)], "verified")
            return discovered[(0, 1)]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(race, ["ordinary", "repair"]))
        self.assertCountEqual(results, ["recovered late", "verified late"])
        self.assertEqual(archive(self.path, 0, 1), (((*KEY, 1004),), 6))
        self.assertEqual(archive(self.path, 5, 1), (((*KEY, 1009),), 6))
        with locked(self.path) as db:
            self.assertEqual(heads(db)["dashboard"], (5, "latest"))
            entries = db.execute("SELECT kind,ref FROM log WHERE kind IN "
                                 "('request','execution','accept') ORDER BY seq").fetchall()
            self.assertEqual(entries, [("request", 0), ("execution", 0), ("accept", 0)])
            print("ARCHIVE", results, entries, "dashboard", heads(db)["dashboard"])
        self.assertEqual(recover(self.path, 10, 1, 10, replace(RIGHT, until=15),
                                 "ordinary"), "recovered")
        self.assertEqual(archive(self.path, 10, 1), (((*KEY, 1014),), 10))

    def test_receipt(self):
        for arrived in (True, False):
            with locked(self.path) as db:
                db.execute("DELETE FROM log")
                db.execute("DELETE FROM accepted WHERE slot=0")
                db.execute("INSERT OR REPLACE INTO unknown VALUES(0,1)")
                db.execute("INSERT INTO log(kind,ref,detail) VALUES('request',0,1)")
                if arrived:
                    db.execute("INSERT INTO accepted VALUES(0,1,?,1)", (csv_text({KEY: 1004}),))
            limited = replace(RIGHT, lookup=False)
            self.assertEqual(recover(self.path, 0, 1, 4, limited, "new"), "receipt required")
            with locked(self.path) as db:
                self.assertEqual(db.execute("SELECT kind FROM log").fetchall(), [("request",)])
                if not arrived:
                    db.execute("INSERT INTO running VALUES(0,1,'normal')")
            if not arrived:
                self.assertEqual(recover(self.path, 0, 1, 4, RIGHT, "new"), "pending")
                with locked(self.path) as db:
                    db.execute("DELETE FROM running")
            status = recover(self.path, 0, 1, 4, RIGHT, "new")
            self.assertEqual(status, "verified" if arrived else "recovered")
            self.assertEqual(archive(self.path, 0, 1)[1], 1 if arrived else 4)
            print("LOOKUP", arrived, status, archive(self.path, 0, 1))

    def test_exclusions(self):
        with locked(self.path) as db:
            db.execute("UPDATE obligations SET policy='withdrawn' WHERE slot=0")
        self.assertEqual(recover(self.path, 0, 1, 6, RIGHT, "new"), "outside release")
        self.assertFalse(archive(self.path, 0, 1))
        with locked(self.path) as db:
            db.execute("INSERT INTO obligations VALUES(0,2,'required',?)", (csv_text({KEY: 1020}),))
        self.assertEqual(recover(self.path, 0, 1, 7, RIGHT, "new"), "outside release")
        self.assertEqual(recover(self.path, 0, 2, 7, RIGHT, "new"), "recovered late")
        self.assertFalse(archive(self.path, 0, 1))
        self.assertEqual(archive(self.path, 0, 2), (((*KEY, 1020),), 7))
        repeated = datetime(2026, 11, 1, 1, 30, tzinfo=UTC).replace(tzinfo=None)
        absent = datetime(2026, 3, 8, 2, 30, tzinfo=UTC).replace(tzinfo=None)
        self.assertEqual(len(instants(repeated, "America/New_York")), 2)
        self.assertEqual(len(instants(absent, "America/New_York")), 0)

    def test_historical(self):
        writer, reader = Receiver("user=report_import"), Reader("user=report_reader")
        first = Release("archive", "one", "accept1", None, self.original.read_bytes())
        second = Release("archive", "two", "accept2", "one", self.revised.read_bytes())
        writer.promote(first)
        self.assertTrue(writer.committed(first))
        writer.promote(second)
        self.assertFalse(writer.committed(first))
        with psycopg.connect("user=report_import") as db:
            db.execute("SET TRANSACTION READ ONLY")
            self.assertEqual(db.execute("SELECT i.operation,d.value FROM report.imports i "
                                        "JOIN report.data d USING(feed,edition) "
                                        "WHERE feed='archive' AND i.edition='one'").fetchall(),
                             [("accept1", 1003)])
        self.assertTrue(reader.read("archive").matches("two", {KEY: 1004}))
