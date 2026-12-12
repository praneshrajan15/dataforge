"""Small standalone checks. No network, real labels or customer databases."""

from __future__ import annotations

import unittest
from dataclasses import replace

from dataforge.energy_links import Generator, Observation, explanations, propose
from scripts.ci.energy.measure import uncertainty
from scripts.ci.energy.population import partition, qualifies
from scripts.ci.energy.predict import parse
from scripts.ci.energy.recipient import reference, signatures
from scripts.ci.energy.rivals import optimize
from scripts.ci.energy.sandbox import replay

A = Generator((7, "A"), 20)
B = Generator((7, "B"), 20)
PAIR = Observation(7, "X", 2023, (A, B), (("A", 20), ("B", 20)))
BOTH = frozenset({A.key, B.key})


class EnergyTest(unittest.TestCase):
    def test_retirement_year(self):
        last = replace(A, status="retired", retirement_year=2023)
        obs = replace(PAIR, listed=(("A", 20),), candidates=(last,))
        self.assertEqual(propose(obs).additions, {A.key})
        self.assertFalse(propose(replace(obs, year=2024)).additions)
        boiler = replace(last, boilers=frozenset(["X"]))
        self.assertFalse(propose(replace(obs, year=2024, candidates=(boiler,))).additions)
        self.assertFalse(propose(replace(obs, candidates=(last, B))).additions)

    def test_plant_convention(self):
        obs = replace(
            PAIR,
            unit="CT-01",
            peers=frozenset(["CT-01", "CT-02"]),
            listed=(),
            candidates=(Generator((7, "G1"), 10), Generator((7, "G2"), 20)),
        )
        self.assertEqual(propose(obs).additions, {(7, "G1")})
        self.assertFalse(propose(replace(obs, peers=frozenset(["CT-01"]))).additions)
        self.assertFalse(propose(replace(obs, peers=frozenset(["CT-01", "X1"]))).additions)

    def test_unresolved_slot_does_not_shrink_the_set(self):
        obs = replace(PAIR, unit="A", listed=(("A", 20), ("missing", 700)), peak=21)
        self.assertEqual(propose(obs).action, "hold")

    def test_atomic_increment(self):
        for existing in (frozenset(), frozenset([A.key]), BOTH):
            o = replace(PAIR, existing=existing)
            self.assertEqual(propose(o).additions, BOTH - existing)
            self.assertEqual(optimize(o), BOTH - existing)
        self.assertEqual(propose(replace(PAIR, existing=BOTH)).action, "keep")

    def test_ambiguity_is_over_sets(self):
        obs = replace(PAIR, listed=(("Z", 20), ("Y", 20)))
        self.assertEqual(explanations(obs), (BOTH,))
        self.assertIsNone(explanations(obs, limit=3))
        fork = propose(replace(obs, listed=(("Z", 20),)))
        self.assertEqual(fork.action, "hold")
        self.assertEqual(len(fork.alternatives), 2)
        self.assertFalse(fork.additions)

    def test_bad_list(self):
        self.assertIsNone(parse("A (20), ???"))
        self.assertEqual(parse("B (20.0), A (20)"), PAIR.listed)
        self.assertEqual(propose(replace(PAIR, malformed=True)).action, "hold")
        self.assertEqual(propose(replace(PAIR, listed=(("A", 20), ("A", 40)))).action, "hold")

    def test_unsupported_identifiers(self):
        self.assertEqual(
            propose(replace(PAIR, candidates=(replace(A, status="retired"), B))).action, "hold"
        )
        self.assertEqual(propose(replace(PAIR, listed=(), unit="B")).action, "hold")
        self.assertEqual(
            propose(replace(PAIR, candidates=(A, replace(B, boilers=frozenset(["X"]))))).action,
            "hold",
        )

    def test_no_plant_alias(self):
        self.assertFalse(
            propose(
                replace(PAIR, candidates=(Generator((8, "A"), 20),), listed=(("A", 20),))
            ).additions
        )

    def test_history_cannot_create_an_absent_generator(self):
        obs = replace(PAIR, candidates=(), listed=(), history=((2019, BOTH),))
        self.assertFalse(propose(obs).additions)

    def test_closure(self):
        index = reference(
            [
                (7, 2023, 7, "X", "A", 3),
                (7, 2023, 7, None, "B", 3),
                (7, 2024, 7, None, "C", 3),
                (2, 2023, 2, "X", "A", 3),
            ]
        )
        group = signatures(index)[7, "X", 2023]
        self.assertEqual(len(group), 3)
        self.assertIn((7, 2023, "generator", "B"), group)

    def test_transaction(self):
        old = {(7, "X", 2023, 7, "A")}
        batch = {(7, "X", 2023, 7, "B")}
        inventory = {(7, "B", 2023)}
        observed, proof = replay(old, batch, inventory)
        self.assertEqual(observed, old | batch)
        self.assertTrue(proof["byte_recovery"])
        self.assertTrue(proof["later_edit_protected"])
        with self.assertRaises(ValueError):
            replay(old, old, inventory)
        with self.assertRaises(ValueError):
            replay(old, batch, set())

    def test_split_is_clustered(self):
        families = {i: i // 2 for i in range(20)}
        cases = {(i, "X", "add"): (2023, BOTH) for i in families}
        result = partition(cases, families)
        sets = [{families[p] for p, _, _ in v} for v in result.values()]
        self.assertTrue(sets[0].isdisjoint(sets[1]))
        self.assertEqual(len(sets[0]), 2)
        self.assertEqual(result, partition(dict(reversed(list(cases.items()))), families))
        self.assertFalse(qualifies({"test": {}, "dev": {}}))

    def test_tie_cannot_win(self):
        results = uncertainty({"dataforge": [1, 0, 1], "rival": [1, 0, 1]})
        self.assertEqual(results["rival"]["paired_bootstrap_lower"], 0)
        self.assertEqual(results["rival"]["ties"], 3)
