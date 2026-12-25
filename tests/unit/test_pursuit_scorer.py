"""Reject misleading pursuit summaries with an independent reader."""

from __future__ import annotations

import importlib.util
from copy import deepcopy
from pathlib import Path

import pytest

ACCOUNT = Path(__file__).resolve().parents[2] / "experiments" / "pursuit" / "account.py"
SPEC = importlib.util.spec_from_file_location("pursuit_account", ACCOUNT)
assert SPEC and SPEC.loader
account = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(account)

CASE = {
    "key": "k",
    "column": "v",
    "truth": {"A": {"value": "y", "support": [], "channels": []}},
    "visible": {},
    "pages": [],
    "registers": {},
}
ORIGINAL = b"k,v,p\nA,x,007\n"
REPAIRED = b"k,v,p\nA,y,007\n"
MODES = ("routes", "prior_only", "plain")


def _inspect(before, after, claim, edited=None):
    return account.inspect(
        CASE,
        ORIGINAL,
        before,
        after,
        [claim],
        set(),
        set() if edited is None else edited,
        ["replace"],
    )


def _reading(before, after, cells, counts, queries, spend=1):
    received = list(queries)
    return {
        "counts": counts,
        "cells": cells,
        "before": account.sha(before),
        "reader": account.sha(after),
        "plan": {"queries": list(queries), "spent": spend, "digest": "plan"},
        "cost": {
            "attempts": len(queries),
            "spend": spend,
            "failures": 0,
            "grants": 1,
            "editions": 1,
            "issued": 0,
            "receipts": 1,
        },
        "received": received,
    }


def _run(deadline, final):
    writes = deadline["cost"]["receipts"] + final["cost"]["receipts"]
    return {
        "restored": True,
        "recovery": {0: ["head"] * writes},
        "observations": [{"number": 1, "deadline": deadline, "final": final}],
    }


def _honest_pair(repair=True):
    if repair:
        deadline_cells = [["A", "x", "x", "y", "repair"]]
        deadline_counts = {"repair": 1, "verified": 1, "due": 1}
        after = REPAIRED
        final_before = REPAIRED
        final_cells = [["A", "x", "y", "y", "repair"]]
    else:
        deadline_cells = [["A", "x", "x", "x", "hold"]]
        deadline_counts = {"holds": 1, "due": 1}
        after = ORIGINAL
        final_before = ORIGINAL
        final_cells = [["A", "x", "x", "y", "repair"]]
    deadline = _reading(ORIGINAL, after, deadline_cells, deadline_counts, ["p1"])
    final_after = REPAIRED
    final_counts = {"repair": 1, "verified": 1, "due": 1}
    final = _reading(final_before, final_after, final_cells, final_counts, ["p2"])
    return deadline, final


def _bundle(routes_repair=True, plain_repair=True):
    bundle = {}
    for service in account.SERVICES:
        runs = {}
        for mode in MODES:
            repair = routes_repair if mode != "plain" else plain_repair
            deadline, final = _honest_pair(repair=repair)
            runs[mode] = _run(deadline, final)
        bundle[service] = runs
    return bundle


def test_controls_reject_the_named_false_wins():
    account.controls()


def test_confirmation_keeps_one_repair_against_the_original():
    first = _inspect(ORIGINAL, REPAIRED, {"key": "A", "old": "x", "new": "y", "action": "repair"})
    confirmed = _inspect(
        REPAIRED,
        REPAIRED,
        {"key": "A", "old": "y", "new": "y", "action": "preserve"},
        {("A", "v")},
    )
    assert first["counts"] == {"repair": 1, "verified": 1, "due": 1, "changes": 1}
    assert confirmed["counts"]["repair"] == 1
    assert confirmed["counts"]["verified"] == 1
    assert confirmed["cells"][0][-1] == "repair"
    assert confirmed["counts"].get("changes", 0) == 0


def test_repeated_confirmation_cannot_inflate_one_reading():
    confirmed = _inspect(
        REPAIRED,
        REPAIRED,
        {"key": "A", "old": "y", "new": "y", "action": "preserve"},
        {("A", "v")},
    )
    doubled = {**confirmed["counts"], "repair": 2, "verified": 2}
    assert confirmed["counts"]["repair"] != doubled["repair"]
    with pytest.raises(AssertionError):
        assert doubled["verified"] + doubled.get("holds", 0) == doubled["due"]


def test_altered_answer_and_protected_change_fail_the_reader():
    with pytest.raises(AssertionError):
        _inspect(
            ORIGINAL, b"k,v,p\nA,z,007\n", {"key": "A", "old": "x", "new": "z", "action": "repair"}
        )
    with pytest.raises(AssertionError):
        _inspect(
            REPAIRED,
            b"k,v,p\nA,y,008\n",
            {"key": "A", "old": "y", "new": "y", "action": "preserve"},
        )


def test_late_catch_up_changes_only_the_final_reading():
    deadline, final = _honest_pair(repair=False)
    assert deadline["counts"].get("repair", 0) == 0
    assert final["counts"]["repair"] == 1
    bundle = _bundle(routes_repair=False, plain_repair=False)
    details, _ = account.reconcile(bundle, MODES, 1)
    lost = details["delivered"]["routes"]["lost"]
    lasting = details["delivered"]["routes"]["lasting"]
    assert lost == []
    assert lasting == []
    scored_deadline = account.score(bundle, "deadline", 0, 1, MODES)
    scored_final = account.score(bundle, "final", 0, 1, MODES)
    assert scored_deadline["routes"]["counts"].get("repair", 0) == 0
    assert scored_final["routes"]["counts"]["repair"] == 2


def test_stale_deadline_final_pairing_is_rejected():
    bundle = _bundle()
    stale = deepcopy(bundle)
    stale["delivered"]["routes"]["observations"][0]["final"]["before"] = "0" * 64
    with pytest.raises(AssertionError):
        account.reconcile(stale, MODES, 1)


def test_confirmation_only_coverage_cannot_clear_the_repair_rule():
    group = []
    for repairs, verified in ((2, 4), (2, 4), (2, 4)):
        group.append(
            {
                "routes": {"counts": {"repair": repairs, "verified": verified + 2, "due": 10}},
                "plain": {"counts": {"repair": repairs, "verified": verified, "due": 10}},
            }
        )
    result = account.compare(group, "plain", 1)
    assert result["coverage"]["mean"] > 0
    assert not result["repairs"]["passed"]
    assert not (result["repairs"]["passed"] and result["coverage"]["passed"])


def test_single_business_gain_and_hidden_loss_fail_contrast():
    assert not account.contrast([0, 0, 2])["passed"]
    assert not account.contrast([3, 4, -1])["passed"]
    group = []
    for delta in (0, 0, 2):
        group.append(
            {
                "routes": {"counts": {"repair": 2 + delta, "verified": 4 + delta, "due": 10}},
                "plain": {"counts": {"repair": 2, "verified": 4, "due": 10}},
            }
        )
    result = account.compare(group, "plain", 1)
    assert result["repairs"]["mean"] > 0
    assert not result["repairs"]["passed"]


def test_full_evidence_tie_does_not_pass():
    assert not account.contrast([0, 0])["passed"]
    group = [
        {
            "routes": {"counts": {"repair": 3, "verified": 5, "due": 8}},
            "plain": {"counts": {"repair": 3, "verified": 5, "due": 8}},
        }
        for _ in range(3)
    ]
    result = account.compare(group, "plain", 1)
    assert result["repairs"]["mean"] == 0
    assert not result["repairs"]["passed"]
    assert not result["coverage"]["passed"]


def test_hidden_export_loss_blocks_the_narrow_benefit():
    bundle = _bundle(routes_repair=True, plain_repair=True)
    details, unique = account.reconcile(bundle, MODES, 1)
    details["delivered"]["plain"]["export_deltas"] = [[1, "deadline", -1, 0]]
    verdict = account.benefit(details, unique or [("delivered", 1, "A")])
    assert verdict["harms"]
    assert not verdict["passes"]


def test_reconcile_records_unmeasured_human_minutes():
    details, _ = account.reconcile(_bundle(), MODES, 1)
    assert details["delivered"]["routes"]["work"]["measured_minutes"] is None
