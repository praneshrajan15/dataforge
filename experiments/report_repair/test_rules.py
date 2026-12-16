"""Historical replay and disproof before any report changes."""

import itertools
import json
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from rules import Approval, Block, Window, calculate, check, review, weekly

from dataforge.reports.onboard import History, Shape, propose

DAY = date(2026, 7, 24)
WEEKS = tuple(DAY - timedelta(weeks=n) for n in reversed(range(4)))
OWNER = Approval("owner", "v2", ("sheet", "query", "file"), "total", 7, 8, 600)


class Rules(unittest.TestCase):
    def test_disagreement(self):
        history = History.model_validate_json(
            Path("tests/reports/cases/weekly/history.json").read_bytes()
        )
        extra = Shape(op="adjust", width=4, step=7, denominator=4, rounding="even")
        variants = history.model_copy(update={"shapes": (*history.shapes, extra)})
        header = "series,period,value\n"
        original = header + f"sa,{DAY},70\nnsa,{DAY},77\nmean4,{DAY},1001\n"
        facts = header + "".join(f"sa,{d},{n}\n" for d, n in zip(WEEKS, (4, 2, 2, 2)))
        facts += f"nsa,{DAY},91\n"
        advice = propose(variants, original.encode(), facts.encode())
        self.assertIsNone(advice["draft"])
        self.assertEqual(advice["series"]["mean4"]["state"], "ambiguous")
        alternatives = review(history)
        self.assertEqual(len(set(alternatives.values())), 6)
        self.assertEqual(alternatives["exact"], (None, None, None))
        self.assertEqual(alternatives["total"], (1002, 1004, 996))
        self.assertEqual(alternatives["away"], (1003, 1004, 996))
        self.assertEqual(alternatives["adjust"], (1002, 1003, 996))
        self.assertEqual(alternatives["away_total"], (1003, 1004, 997))
        self.assertEqual(alternatives["truncate"], (1002, 1003, 997))
        print("REVIEW", json.dumps(alternatives))

    def test_full_domain(self):
        inputs = list(itertools.product(range(-4, 5), repeat=4))
        for policy in ("adjust", "total"):
            self.assertEqual(check(policy, policy, inputs), 13122)
        for wrong in ("away", "adjust", "away_total", "truncate", "exact", "short"):
            with self.assertRaisesRegex(Block, "counterexample") as error:
                check("total", wrong, inputs)
            print("DEFEATED", wrong, error.exception)
        for domain in ([], inputs[:-1], inputs[1:] + [inputs[1]]):
            with self.assertRaisesRegex(Block, "domain"):
                check("total", "total", domain)
        for terms in ((4, 0, 0, 0), (0, 0, 4, 0)):
            self.assertEqual(weekly(1000, terms, "total"), 1001)
        self.assertEqual(calculate(1000, (4, 0, 0, 0), "short"), 1000)
        self.assertEqual(calculate(1000, (0, 0, 4, 0), "short"), 1001)

    def test_authority(self):
        window = Window("sheet", DAY, "v2", 1001)
        data = [("sa", d, v) for d, v in zip(WEEKS, (4, 2, 2, 2))]
        rejected = replace(OWNER, actor="", order="adjust")
        for grant in (None, rejected, replace(OWNER, version="old"), replace(OWNER, end=6)):
            with self.assertRaises(Block):
                window.resolve(grant, data, 10)
        self.assertEqual(window.resolve(OWNER, data, 10), 1004)
        for rows in (data[:-1], data + data[:1], data + [("other", DAY, 2)],
                     [("sa", DAY - timedelta(weeks=4), 4)] + data[1:]):
            with self.assertRaises(Block):
                window.resolve(OWNER, rows, 10)
        with self.assertRaises(Block):
            window.resolve(OWNER, data, 600)
        with self.assertRaises(Block):
            replace(window, report="copy").resolve(OWNER, data, 10)
