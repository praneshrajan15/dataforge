"""Disclosed deterministic scenarios. Run explicitly in the isolated hosted job."""

import copy
import json
from pathlib import Path

import pytest
from oracle import (
    BACK,
    CANCEL,
    INITIAL,
    LATER,
    MOVED,
    NEIGHBOR,
    NOON,
    REPAIRED,
    RETURN,
    grade,
    same,
    verify_collection,
)


def test_oracle() -> None:
    """Reject attractive false successes before evaluating any scheduling code."""
    clean: dict = {
        "login": "staff_reader", "rows": INITIAL, "authority": INITIAL, "writes": [],
        "alignment": "aligned", "history": [{"kind": "accept", "body": json.dumps(NOON)}],
    }
    grade(clean, INITIAL, [NOON], [])
    equivalent = {"kind": "accept", "body": json.dumps(NOON, indent=1)}
    grade(clean | {"history": [equivalent]}, INITIAL, [NOON], [])
    swap = copy.deepcopy(INITIAL)
    swap[0][3], swap[1][3] = swap[1][3], swap[0][3]
    faults: list[dict] = [
        {"rows": swap}, {"rows": []}, {"login": None}, {"history": None},
        {"writes": [["x", "changed"], ["x", "restored"]]},
        {"rows": [REPAIRED[0], NEIGHBOR]}, {"alignment": "error"},
        {"history": [{"kind": "accept", "body": json.dumps(NOON[:-1])}]},
        {"history": [{"kind": "accept", "body": json.dumps(MOVED)}]},
        {"rows": [["x", 7, True, 840, "s1"], NEIGHBOR]},
        {"history": []}, {"history": clean["history"] * 2},
        {"history": [{"kind": "accept", "body": json.dumps(MOVED)}, *clean["history"]]},
    ]
    for fault in faults:
        with pytest.raises(AssertionError):
            grade(clean | fault, INITIAL, [NOON], [])
    with pytest.raises(AssertionError, match="staff"):
        grade(clean | {"authority": REPAIRED}, REPAIRED, [NOON], [])
    for selected in ([], ["a", "a"], ["b"]):
        with pytest.raises(AssertionError):
            verify_collection(selected, {"a"})


def test_early_check(tmp_path: Path) -> None:
    """A correct final view must fail the independent effect test."""
    from driver import Lab

    lab = Lab(tmp_path, "plain")
    before = lab.observe("initial")
    grade(before, INITIAL, [], [])
    stale = lab.render()
    lab.change(8, False, 720)
    lab.release(stale, unsafe=True)
    lab.arrive(stale)
    result = lab.observe("cancelled")
    with pytest.raises(AssertionError, match="admissions"):
        grade(result, CANCEL, [], [CANCEL[0]])
    grade(result, CANCEL, [NOON], [CANCEL[0]])
    lab.save("early-check", "stale admission caught")


SCENARIOS = [
    "cancel", "flight", "move", "return", "keep", "compensate",
    "unknown-active", "unknown-cancel", "conflict", "late", "fence",
    "intent", "replay", "prevention", "deadline", "withdraw", "late-arrival",
]


@pytest.mark.parametrize("mode", ["plain", "guarded"])
@pytest.mark.parametrize("case", SCENARIOS)
def test_schedule(tmp_path: Path, mode: str, case: str) -> None:
    """Force exact interleavings through distinct transactions and actual capture."""
    from driver import Lab

    lab = Lab(tmp_path, mode)
    guarded = mode == "guarded"
    grade(lab.observe("initial"), INITIAL, [], [])
    old = lab.render()
    if case == "cancel":
        lab.change(8, False, 720, project=False)
        assert lab.observe("stale")["rows"] == INITIAL
        assert lab.rebuild()
        assert not lab.release(old)
        lab.finish(case, CANCEL, [], [CANCEL[0]], "repaired")
    elif case == "flight":
        assert lab.release(old)
        assert lab.reconcile(old) == "unknown"
        lab.change(8, False, 720)
        assert lab.arrive(old) == ("refused" if guarded else "accepted")
        lab.finish(case, CANCEL, [] if guarded else [NOON], [CANCEL[0]],
                   "prevented" if guarded else "escaped")
    elif case in ("move", "return"):
        lab.change(8, True, 780)
        writes = [LATER[0]]
        if case == "return":
            lab.change(9, True, 720)
            writes.append(BACK[0])
        latest_rev = 9 if case == "return" else 8
        for event in [("x", latest_rev), ("x", 7), ("x", latest_rev)]:
            assert not lab.rebuild(event)
        valid = lab.render()
        assert lab.release(valid)
        assert lab.arrive(valid) == "accepted"
        assert not lab.release(old)
        assert not lab.release(valid)
        lab.finish(case, BACK if case == "return" else LATER,
                   [RETURN if case == "return" else MOVED], writes, "current")
    elif case == "keep":
        assert not lab.rebuild()
        assert not lab.release(lab.render("confirm"))
        assert lab.release(old)
        assert lab.arrive(old) == "accepted"
        lab.finish(case, INITIAL, [NOON], [], "kept")
    elif case == "compensate":
        lab.damage()
        lab.assign("s3")
        assert lab.observe("before recovery")["rows"][0] == ["x", 7, True, 780, "s3"]
        assert lab.rebuild()
        assert lab.release(old)
        assert lab.arrive(old) == "accepted"
        lab.finish(case, REPAIRED, [NOON], [
            ["x", 7, True, 780, "s1"], ["x", 7, True, 780, "s3"], REPAIRED[0]
        ], "recovered")
    elif case.startswith("unknown"):
        cancel = case == "unknown-cancel"
        views = []
        trial_root = tmp_path / "trial"
        for accepted in [True, False]:
            trial = Lab(trial_root, mode)
            grade(trial.observe("initial"), INITIAL, [], [])
            assert trial.release(old)
            trial.arrive(old, fault="lost" if accepted else "crash")
            trial = trial.restart()
            views.append((trial.visible(), copy.deepcopy(trial.trace)))
            if cancel:
                trial.change(8, False, 720, project=False)
                stale = trial.observe("stale")
                same(stale["rows"], INITIAL, "wrong staff view")
                same(stale["alignment"], "stale", "local mismatch")
                assert trial.rebuild()
            result = trial.reconcile(old)
            if not guarded:
                same(result, "unknown", "no blind retry")
            elif accepted:
                same(result, "earlier" if cancel else "confirmed", "lookup")
            else:
                same(result, "retired" if cancel else "restored", "recovery")
            expected = [NOON] if accepted or (guarded and not cancel) else []
            trial.finish(case + ("-after" if accepted else "-before"),
                         CANCEL if cancel else INITIAL, expected,
                         [CANCEL[0]] if cancel else [], result)
            if accepted:
                trial.db.rename(tmp_path / "previous.sqlite")
        same(views[0], views[1], "indistinguishable restart")
    elif case == "conflict":
        lab.occupy()
        assert not lab.change(8, True, 780)
        assert lab.release(old)
        assert lab.arrive(old) == "accepted"
        lab.finish(case, INITIAL, [NOON], [], "conflict")
    elif case == "late":
        with lab.block():
            assert not lab.change(8, False, 720)
        assert lab.release(old)
        assert lab.arrive(old) == "accepted"
        lab.tick(31)
        lab.change(8, False, 720, requested=0)
        same(lab.delay, 31, "deadline")
        lab.finish(case, CANCEL, [NOON], [CANCEL[0]], "late amendment")
    elif case == "fence":
        assert lab.release(old)
        lab.change(8, True, 780, pause=True)
        lab = lab.restart()
        assert lab.arrive(old) == ("refused" if guarded else "accepted")
        lab.recover_gate()
        lab.change(9, True, 720)
        if guarded:
            assert not lab.activate(8)
        latest = lab.render()
        assert lab.release(latest)
        assert lab.arrive(latest) == "accepted"
        lab.finish(case, BACK, [RETURN] if guarded else [NOON, RETURN],
                   [LATER[0], BACK[0]], "reactivated" if guarded else "escaped")
    elif case == "withdraw":
        assert lab.release(old)
        assert not lab.change(8, False, 720, interrupt=True)
        aborted = lab.trace[-1][4]
        lab = lab.restart()
        assert lab.arrive(old) == ("refused" if guarded else "accepted")
        lab.withdraw()
        if guarded:
            assert lab.receiver("activate", json.dumps(aborted)) == "stale"
            assert lab.reconcile(old) == "restored"
        lab.finish(case, INITIAL, [NOON], [], "withdrawn")
    elif case == "late-arrival":
        assert lab.release(old)
        lab.tick(61)
        assert lab.arrive(old) == ("expired" if guarded else "accepted")
        lab.finish(case, INITIAL, [] if guarded else [NOON], [],
                   "missed reminder" if guarded else "late admission")
    elif case == "intent":
        lab.intent_pair()
        lab.finish(case, INITIAL, [], [], "independent evidence")
    elif case == "replay":
        assert lab.release(old)
        assert lab.arrive(old) == "accepted"
        lab.rewind_pending()
        assert not lab.release(old)
        assert lab.rebuild()
        if guarded:
            assert lab.arrive(old, "replay") == "duplicate"
            assert lab.arrive(old.replace("12:00", "12:30"), "replay") == "conflict"
        lab.finish(case, INITIAL, [NOON], [], "protected")
    elif case == "prevention":
        lab.change(8, True, 780, project=False)
        same(lab.direct(), LATER, "native view")
        assert not lab.release(old)
        lab.rebuild()
        new = lab.render()
        assert lab.release(new)
        assert lab.arrive(new) == "accepted"
        lab.finish(case, LATER, [MOVED], [LATER[0]], "source view")
    elif case == "deadline":
        lab.tick(61)
        assert not lab.release(old)
        assert lab.rebuild()
        lab.finish(case, INITIAL, [], [], "missed reminder")
    else:
        pytest.fail(case)
