"""Hand-counted regression cases and independent grader probes."""
from copy import deepcopy
from unittest import TestCase

import reference
from audit import _matches
from reporting_engine.certify import certify
from reporting_engine.continuity import solve
from reporting_engine.service_media import intake, observe, render, source


def make(wave: int, seed: int, rev: int, prepared: bool) -> tuple[dict, dict]:
    """A complete roster can settle the group test before resolving site identities."""
    units = [[u, u, 4, 9, 0] for u in "ABC"]
    parents = [["x", 3, "yes"], ["y", 3, "yes"]]
    edges = [[p, u] for p in "xy" for u in "ABC"]
    if rev == 2:
        parents.pop()
        edges = edges[:3]
    if rev in (3, 4, 5, 7):
        parents[1][2] = "maybe"
    if rev >= 8:
        edges = [["x", "A"], ["y", "C"]]
    if rev == 9:
        parents[1][1] = 0
    live = dict(units=units, parents=parents, edges=edges, end=7)
    charter = dict(population="active", exception="all", gap=0, grain="unit")
    menu = [dict(id=p+u, cost=1, delay=1, until=4, purpose="report", test=[p, u])
            for p, u in (("y", "*"), ("x", "A"), ("x", "B"))] if rev in (4, 5, 7) else []
    if rev == 5:
        menu[0]["uncertain"] = True
        menu[1]["until"] = 1
        menu[2]["purpose"] = "marketing"
    x = dict(live=live, past=[], policy=charter, glossary={}, menu=menu, now=0, horizon=30,
             answers={}, budget=0 if rev == 7 else 2, decision_due=2, due=3,
             prior=[["one", "starts", 2, True], ["two", "episodes", 3, True]])
    return x, {"y*": "unknown" if rev == 5 else "no", "xA": "no", "xB": "yes"}


def checks() -> None:
    """Try to invalidate both scoring and release before the withheld installations."""
    reference.self_test()
    check = TestCase()
    x, _ = make(0, 0, 1, False)
    valid = reference.finish(x)
    assert valid["claims"]["starts"] == [1] and valid["claims"]["newA"] == [0, 1]
    assert valid["claims"]["priorone"] == [1] and valid["claims"]["rate"] == [3333]
    certify(x, solve(x))
    valid["worlds"].reverse()
    certify(x, valid)
    _matches(valid, reference.finish(x))
    for defect in ("drop", "duplicate", "guess", "missing", "stale"):
        bad = deepcopy(valid)
        if defect == "drop":
            bad["worlds"].pop()
        elif defect == "duplicate":
            bad["worlds"].append(bad["worlds"][0])
        elif defect == "guess":
            bad["claims"]["newA"] = [0]
        elif defect == "missing":
            del bad["claims"]["priortwo"]
        else:
            bad["claims"]["starts"] = [2]
        with check.assertRaises(ValueError):
            certify(x, bad)
        with check.assertRaises(AssertionError):
            _matches(bad, reference.finish(x))
    stale = reference.finish(make(0, 0, 8, False)[0])
    changed = reference.finish(make(0, 0, 9, False)[0])
    with check.assertRaises(AssertionError):
        _matches(stale, changed)
    swapped = deepcopy(stale)
    swapped["claims"]["newB"], swapped["claims"]["newA"] = (
        swapped["claims"]["newA"], swapped["claims"]["newB"])
    with check.assertRaises(AssertionError):
        _matches(swapped, stale)
    for rev in range(1, 10):
        case, vault = make(0, 0, rev, False)
        while True:
            result = solve(case)
            assert reference.score(case, result) == reference.optimal(case)
            if "ask" not in result:
                certify(case, result)
                break
            ident = result["ask"]
            case["answers"][ident] = vault[ident]
            case["now"] += 1
            case["budget"] -= 1
    case, _ = make(0, 0, 5, False)
    assert "ask" not in solve(case)
    case["answers"]["y*"] = "unknown"
    certify(case, solve(case))
    for key, extra in (("scope", {"policy": {"new_clause": 2}}),
                       ("conflict", {"glossary": {"gap": 2}})):
        altered = dict(x, **extra)
        assert solve(altered) == reference.finish(altered) == {"hold": key}
        certify(altered, solve(altered))
    empty = dict(x, live=dict(x["live"], units=[], parents=[], edges=[]))
    assert solve(empty)["claims"]["rate"] == [None]
    certify(empty, solve(empty))
    formats = ["csv", "sql", "xlsx"]
    files = source(x, formats)
    assert intake(files, formats) == x
    files["sql"].append(files["sql"][-1])
    with check.assertRaises(ValueError):
        intake(files, formats)
    files = render(valid["claims"], formats)
    assert observe(files, formats) == valid["claims"]
    files["sql"][0][-1] ^= 1
    with check.assertRaises(ValueError):
        observe(files, ["sql", "csv", "xlsx"])
    import base64
    import io

    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(base64.b64decode(files["xlsx"])))
    for formula in ("=1", "=IF(C2=1,D2,0)"):
        book["Reader"]["E2"] = formula
        stream = io.BytesIO()
        book.save(stream)
        with check.assertRaises(ValueError):
            observe({"xlsx": base64.b64encode(stream.getvalue())}, ["xlsx"])
    print("PRACTICE verified authority, proof mutations, independent readings and stale caches")


if __name__ == "__main__":
    checks()
