"""Challenge discovery and premises without opening any writer."""

import unittest
from dataclasses import replace

from discovery import Event, Mapping, native, observation, search, value
from proof import challenge, oracle, probes, prove
from rules import Block


class Proof(unittest.TestCase):
    def test_search(self):
        catalog = {("p", "a", "b"), ("p", "b"), ("q", "b")}
        for field in ("p", "q"):
            mapping = Mapping(("rate", "2026-07-02"), "feed", field, "delta", "r1")
            receipt = Event(mapping.key, "feed", "delta", True, "r1")
            current, _ = oracle(mapping, 115, 2, True)
            chosen, count = search(("p", "a", "b"), mapping, probes(mapping))
            self.assertNotIn(chosen, catalog)
            for expr in (chosen, native(mapping)):
                proof = prove(mapping, (receipt,), current, "v1", expr)
                self.assertEqual(proof.coverage, 1608)
                self.assertEqual(value(expr, current), 117)
                self.assertEqual(value(expr, oracle(mapping, 118, 3, True)[0]), 121)
            print("SEARCH", field, count, chosen, proof.coverage)
            for opts in ({"seconds": 0}, {"limit": 1}):
                with self.assertRaisesRegex(Block, "exhausted"):
                    search((), mapping, probes(mapping), **opts)

    def test_premises(self):
        binding = Mapping(("m", "2026-07-01"), "ledger", "p", "a1", "r")
        witness = Event(binding.key, "ledger", "a1", True, "r")
        now, _ = oracle(binding, 115, 2, True)
        expr = native(binding)
        for invalid in ((), (replace(witness, source="other"),),
                        (replace(witness, key=("m", "2026-07-02")),),
                        (replace(witness, version="future"),),
                        (witness, replace(witness, included=False))):
            with self.assertRaises(Block):
                observation(binding, invalid)
            with self.assertRaisesRegex(Block, "event evidence"):
                prove(binding, invalid, now, "old", expr)
        for domain in ((range(119), range(4), (False, True)), (), (range(0),)):
            with self.assertRaisesRegex(Block, "premise"):
                prove(binding, (witness,), now, "old", expr, domain)
        for wrong in (("q", "b"), ("p", "b"), ("p", "a", "b")):
            with self.assertRaisesRegex(Block, "dependency|counterexample"):
                prove(binding, (witness,), now, "old", wrong)

    def test_weak_examples(self):
        mapping = Mapping(("m", "2026-07-01"), "ledger", "p", "a1", "r")
        with self.assertRaisesRegex(Block, "counterexample"):
            challenge(mapping, lambda x: min(120, x.p + x.b + (0 if x.included else x.a)))
        with self.assertRaisesRegex(Block, "counterexample"):
            challenge(mapping, lambda x: x.p + 2 + (0 if x.included else x.a))
        for n, b, capped, frozen in ((115, 2, 117, 117), (118, 2, 120, 120),
                                     (119, 2, 120, 121), (118, 3, 120, 120)):
            row, expected = oracle(mapping, n, b, True)
            self.assertEqual(min(120, row.p + row.b), capped)
            self.assertEqual(row.p + 2, frozen)
            if n + b > 120:
                self.assertEqual(expected, 121)
                self.assertNotEqual(expected, capped)
            if b == 3:
                self.assertNotEqual(expected, frozen)
