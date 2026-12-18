"""Observed repair across distinct entry points, before the scored change."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from discovery import Event, Mapping, Point
from judge import Fault, Observation, Register, assess, audit_switches, consume
from repair import Feed, Grant, investigate, publish, read, stage_all
from rules import Block
from surfaces import Line, book_save, csv_text, digest, init_db, recalc, sql_save

REPORTS = ("query", "sheet", "file")
STARTS = (("query",), ("sheet",), ("file",), REPORTS)


def grant_for(names, roster, links):
    rights = frozenset(f"{n}/{a}" for n in names for a in ("read", "edit", "publish"))
    return Grant("approved", names, ("current", "weekly"), 20, links, rights, roster)


def supply(directory, names, rows, initial):
    result = {}
    if "query" in names:
        result["query"] = sql_save(rows)
    if "sheet" in names:
        book = directory / "given.xlsx"
        book_save(book, rows)
        recalc(book)
        result["sheet"] = book
    if "file" in names:
        export = directory / "given.csv"
        export.write_bytes(csv_text(initial))
        result["file"] = export
    return result


def as_rows(amounts):
    return tuple((*key, amount) for key, amount in amounts.items())


def exercise(directory, names, method, rows, initial, mandate, source, expected, refresh,
             next_expected):
    """Drive the same consumer actions for the maintained and search procedures."""
    locations = supply(directory, names, rows, initial)
    originals = read(locations, mandate, 0)
    stamps = {k: digest(p) for k, p in locations.items() if k != "query"}
    store = Register(directory, locations)
    intended = store.history()
    seen = []
    for clock, evidence, desired in ((0, source, expected), (5, refresh, next_expected)):
        live = store.current()
        before = read(live, mandate, clock)
        plan = investigate(before, mandate, evidence, method)
        staged = stage_all(directory, plan, live, clock + 1)
        result = publish(plan, store.current(), staged, mandate, evidence, clock + 2)
        if live != result:
            store.insert(result)
            intended.append({k: str(v) for k, v in result.items()})
        audit_switches(store.history(), intended)
        history = [consume(k, v, clock + 3) for k, v in store.current().items()]
        due = {n: (Path(result[n]).name, as_rows(desired)) for n in names}
        if assess(history, due, clock + 5):
            raise Fault("late correction")
        after = read(store.current(), mandate, clock + 3)
        for name in names:
            for prior, updated in zip(before[name].rows, after[name].rows, strict=True):
                if prior.note != updated.note or (prior.key[0] == "spare" and prior != updated):
                    raise Fault("protected edit")
        seen.append((plan, history))
        print("OBSERVED", json.dumps({"arm": method, "attempts": plan.attempts,
              "readers": [vars(o) for o in history]}))
    if read(locations, mandate, 9) != originals or any(
            digest(locations[k]) != v for k, v in stamps.items()):
        raise Fault("original changed")
    return seen


class Delivery(unittest.TestCase):
    def setUp(self):
        init_db()
        self.key = ("current", "2026-07-17")
        self.mapping = Mapping(self.key, "origin", "p", "event", "r2")
        self.record = Event(self.key, "origin", "event", True, "r2")
        self.pt = Point(115, 115, 2, 5, 1)
        self.facts = Feed((self.record,), {self.key: self.pt}, {})
        self.original = Line(self.key, Point(110, 110, 2, 5, 0), ("p", "a", "b"), "keep")
        self.other = Line(("spare", "2026-07-17"), self.pt, ("q",), "protect")

    def directory(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name)

    def test_entry_points(self):
        june, july = ("weekly", "2026-06-26"), ("weekly", "2026-07-31")
        initial = {june: 1003, self.other.key: 115, self.key: 117, july: 1003}
        w = Line(june, self.pt, ("adjust",), "weekly", 1001, (4, 2, 2, 2))
        rows = (w, self.other, self.original, replace(w, key=july))
        windows = {k: (1001, (4, 2, 2, 2)) for k in (june, july)}
        first = replace(self.facts, windows=windows)
        fresh = replace(first, inputs={self.key: replace(self.pt, p=118)})
        for names in STARTS:
            mandate = grant_for(names, tuple(initial), (self.mapping,))
            for method in ("search", "native"):
                observed = exercise(self.directory(), names, method, rows, initial, mandate, first,
                                    {**initial, july: 1004}, fresh,
                                    {**initial, self.key: 120, july: 1004})
                self.assertEqual(len(observed), 2)

    def test_kept_and_unknown(self):
        correct = replace(self.original, point=replace(self.pt, included=0),
                          expr=("p", "open", "b"))
        for names in STARTS:
            folder = self.directory()
            initial = {self.key: 122, self.other.key: 115}
            loc = supply(folder, names, (correct, self.other), initial)
            grant = grant_for(names, tuple(initial), (self.mapping,))
            before = read(loc, grant, 0)
            before_keep = replace(self.record, included=False)
            keep = Feed((before_keep,), {self.key: correct.point}, {})
            for missing in ((), (self.record, before_keep)):
                with self.assertRaisesRegex(Block, "event"):
                    investigate(before, grant, replace(keep, versions=missing), "search")
            plan = investigate(before, grant, keep, "search")
            self.assertEqual(stage_all(folder, plan, loc, 1), loc)
            self.assertEqual(read(loc, grant, 2), before)

    def test_intervening_edit(self):
        folder = self.directory()
        names = ("sheet",)
        grant = grant_for(names, (self.key,), (self.mapping,))
        early = replace(self.original, point=replace(self.original.point, b=0), expr=("p", "a"))
        loc = supply(folder, names, (early,), {self.key: 115})
        old = replace(self.facts, inputs={self.key: replace(self.pt, b=0)})
        before = read(loc, grant, 0)
        plan = investigate(before, grant, old, "search")
        with self.assertRaisesRegex(Block, "amount lacks support"):
            stage_all(folder, replace(plan, amounts={self.key: 999}), loc, 1)
        stale = stage_all(folder, plan, loc, 1)
        other = {"sheet": folder / "analyst.xlsx"}
        book_save(other["sheet"], (self.original,))
        recalc(other["sheet"])
        with self.assertRaisesRegex(Block, "stale"):
            publish(plan, other, stale, grant, old, 2)
        now = read(other, grant, 2)
        with self.assertRaisesRegex(Block, "mismatch"):
            investigate(now, grant, old, "search")
        revised = investigate(now, grant, self.facts, "search")
        later = stage_all(folder, revised, other, 3)
        with self.assertRaisesRegex(Block, "authority"):
            publish(revised, other, later, grant, self.facts, 20)
        with self.assertRaisesRegex(Block, "stale"):
            publish(revised, other, later, grant, old, 4)
        self.assertEqual(consume("sheet", publish(revised, other, later, grant, self.facts, 4)
                                 ["sheet"], 4).values, ((*self.key, 117),))
        with self.assertRaisesRegex(Block, "authority"):
            read({"unlisted": loc["sheet"]}, grant, 4)

    def test_judge(self):
        rows = (("a", "2026-07-03", 5), ("b", "2026-07-03", 4))
        good = Observation("file", "v2", rows, 2)
        target = {"file": ("v2", rows)}
        self.assertEqual(assess([good], target, 3), 0)
        for bad, reason in (([], "membership"), ([good, good], "membership"),
                            ([replace(good, edition="v1")], "old edition"),
                            ([replace(good, values=(("a", rows[0][1], 4),
                                                    ("b", rows[1][1], 5)))], "business keys")):
            with self.assertRaisesRegex(Fault, reason):
                assess(bad, target, 3)
        for history in (["v1", "bad", "v2"], ["v1", "v2", "v2"]):
            with self.assertRaisesRegex(Fault, "write history"):
                audit_switches(history, ["v1", "v2"])
