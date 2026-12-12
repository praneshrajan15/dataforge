"""Reconcile the archived aggregate measurements without retrieving any source data."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from statistics import fmean

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "bench" / "energy"


def load(name):
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


class ResultTest(unittest.TestCase):
    def test_same_predictions(self):
        dev, test = load("dev"), load("test")
        self.assertEqual(dev["seal"], test["seal"])
        self.assertEqual(dev["audit"], test["audit"])
        self.assertEqual(test["audit"], load("audit")["alternate"])
        self.assertNotEqual(test["scoring_run"], dev["scoring_run"])
        self.assertEqual(dev["partition"], "dev")
        self.assertEqual(test["partition"], "test")
        self.assertEqual(len(test["seal"]["inputs"]), 36)
        self.assertEqual(sum(test["seal"]["actions"].values()), test["seal"]["rows"])

    def test_mass_and_recovery(self):
        for name in ("dev", "test"):
            r = load(name)
            sizes = r["family_sizes"]
            populations = r["audit"]["split"][name]
            self.assertEqual(len(sizes), populations["add"]["families"])
            self.assertEqual(sum(sizes), populations["add"]["units"])
            self.assertEqual(r["methods"]["reviewed"]["mean_family"], 1)
            for arm in ("dataforge", "calibrated"):
                method = r["methods"][arm]
                self.assertEqual(method["counts"]["proposed_after_retirement"], 0)
                self.assertEqual(method["strata"]["target_retired"]["verified"], 0)
                self.assertLessEqual(
                    method["mean_family"], r["family_ceiling_if_prior_retirement_held"]
                )
            for arm, method in r["methods"].items():
                counts = method["counts"]
                for left, right in (
                    ("target_retired", "no_prior_retirement"),
                    ("single", "multi"),
                    ("without_matching_source", "some_matching_source"),
                ):
                    for metric, field in (("count", "add"), ("verified", "add_verified")):
                        self.assertEqual(
                            sum(method["strata"][b][metric] for b in (left, right)), counts[field]
                        )
                for kind in ("add", "preserve", "excluded"):
                    self.assertEqual(counts[kind], populations[kind]["units"])
                    self.assertLessEqual(counts[kind + "_verified"], counts[kind + "_direct_exact"])
                self.assertEqual(
                    counts["add_changed"] + counts["missed_without_edit"], counts["add"]
                )
                self.assertEqual(
                    counts["add_direct_exact"]
                    + counts["partial_cases"]
                    + counts["unverified_cases"]
                    + counts["missed_without_edit"],
                    counts["add"] + counts["preserve_changed"] + counts["excluded_changed"],
                )
                for key in (
                    "retry",
                    "stale_rejected",
                    "readback",
                    "byte_recovery",
                    "rebuild",
                    "later_edit_protected",
                ):
                    self.assertIs(method["replay"][key], True)
                if arm == "reviewed":
                    continue
                scores = r["family_scores"][arm]
                self.assertAlmostEqual(fmean(scores), method["mean_family"])
                solved = 0
                for size, fraction in zip(sizes, scores, strict=True):
                    self.assertTrue(0 <= fraction <= 1)
                    self.assertAlmostEqual(fraction * size, round(fraction * size))
                    solved += round(fraction * size)
                self.assertEqual(solved, counts["add_verified"])

    def test_paired_claim(self):
        r = load("test")
        scores = r["family_scores"]
        self.assertEqual(set(scores) - {"dataforge"}, set(r["pairs"]))
        self.assertEqual(len(r["pairs"]), 6)
        for arm, pair in r["pairs"].items():
            d = [x - y for x, y in zip(scores["dataforge"], scores[arm], strict=True)]
            self.assertAlmostEqual(fmean(d), pair["delta"])
            self.assertEqual(sum(x > 0 for x in d), pair["wins"])
            self.assertEqual(sum(x < 0 for x in d), pair["losses"])
            self.assertAlmostEqual((sum(d) - max(d)) / (len(d) - 1), pair["leave_one_out_min"])
        self.assertEqual(
            r["checks"]["margin"], min(p["delta"] for p in r["pairs"].values()) >= 0.05
        )
        self.assertEqual(
            r["checks"]["simultaneous_lower"],
            min(p["paired_bootstrap_lower"] for p in r["pairs"].values()) > 0,
        )
        self.assertEqual(r["measured_gates_pass"], all(r["checks"].values()))
        counts = r["methods"]["dataforge"]["counts"]
        self.assertEqual(
            r["checks"]["queue"],
            all(
                counts["review_queue"] <= r["methods"][arm]["counts"]["review_queue"]
                for arm in r["pairs"]
            ),
        )
        self.assertEqual(
            r["checks"]["controls"],
            all(counts[k] == counts[k + "_verified"] for k in ("preserve", "excluded")),
        )
        self.assertEqual(
            r["checks"]["no_extra_edits"], counts["unverified_cases"] + counts["partial_cases"] == 0
        )
        self.assertEqual(
            r["checks"]["no_broken_groups"],
            counts["membership_broken"] + counts["direct_exact_group_wrong"] == 0,
        )
