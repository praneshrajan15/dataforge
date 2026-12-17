"""Exhaustive synthetic report judge. No worker or fixture dependencies."""

from collections.abc import Iterator
from itertools import product
from operator import itemgetter

_FIELDS = ("population", "exception", "gap", "grain")
_SPACE = (("active", "head", "entry"), ("all", "omit", "rescue"), (0, 2, 99), ("unit", "site"))
_Rows = list[tuple[list, dict]]
_Value = tuple[int, int, int, int]


def _assignments(data: dict) -> Iterator[list]:
    choices = []
    for p, _, state in data["parents"]:
        targets = {u for source, u in data["edges"] if source == p and state != "no"}
        choices.append(sorted(targets) + ([] if state == "yes" else [None]))
    for targets in product(*choices):
        transfers = sorted(
            [parent[0], u]
            for parent, u in zip(data["parents"], targets, strict=True)
            if u is not None
        )
        if len({u for _, u in transfers}) == len(transfers):
            yield transfers


def _report(data: dict, rule: tuple, transfers: list, decisions: list) -> dict:
    population, exception, gap, grain = rule
    end = data["end"]
    end_times = {p: last for p, last, _ in data["parents"]}
    last = {u: end_times[p] for p, u in transfers}
    sites = {site for _, site, *_ in data["units"]}
    counted = []
    for u, site, opened, closed, flag in data["units"]:
        admitted = {
            "entry": 1 <= opened <= end,
            "active": opened <= end and closed >= 1,
            "head": opened <= end <= closed,
        }
        continues = u in last and opened - last[u] <= gap + 1
        if not admitted[population]:
            continue
        if flag and (exception == "omit" or (exception == "rescue" and not continues)):
            continue
        counted.append((site, u if grain == "unit" else site, continues))

    keys = {key for _, key, _ in counted}
    starts = {(s, k) for s, k, carried in counted if not carried}
    out = {
        "episodes": len(counted),
        "starts": len(starts),
        "rate": 10000 * len(starts) // len(keys) if keys else None,
    }
    for site in sites:
        out["local" + site] = sum(s == site for s, _, _ in counted)
        out["new" + site] = sum(s == site for s, _ in starts)
    for name, key, bound, prior in decisions:
        value = out[key]
        out["prior" + name] = None if value is None else int((value >= bound) != prior)
    return out


def _positive(world: list, test: list) -> bool:
    parent, target = test
    return any(parent == p and target in (u, "*") for p, u in world[-1])


def _enumerate(x: dict) -> tuple[_Rows, str | None]:
    rules = list(product(*_SPACE))
    for clauses in (x["policy"], x["glossary"]):
        for key, value in clauses.items():
            if key not in _FIELDS:
                return [], "scope"
            i = _FIELDS.index(key)
            if type(value) is not type(_SPACE[i][0]) or value not in _SPACE[i]:
                return [], "scope"
            rules = [r for r in rules if r[i] == value]

    for row in x["past"]:
        data = row["data"]
        possible = list(_assignments(data))
        required = row["observed"].items()
        rules = [
            r
            for r in rules
            if any(required <= _report(data, r, a, []).items() for a in possible)
        ]

    tests = {m["id"]: m["test"] for m in x["menu"]}
    rows = []
    for a in _assignments(x["live"]):
        for r in rules:
            world = [*r, a]
            if all(
                reply == "unknown" or _positive(world, tests[k]) == (reply == "yes")
                for k, reply in x["answers"].items()
            ):
                rows.append((world, _report(x["live"], r, a, x["prior"])))
    return rows, None if rows else "conflict"


def _finish(rows: _Rows, hold: str | None) -> dict:
    if hold:
        return {"hold": hold}
    claims = {}
    for key in rows[0][1]:
        support = {values[key] for _, values in rows}
        claims[key] = sorted(support, key=lambda v: (v is not None, v))
    return {"worlds": [world for world, _ in rows], "claims": claims}


def finish(x: dict) -> dict:
    """Return the complete report justified by evidence already acquired."""
    return _finish(*_enumerate(x))


def _options(x: dict, rows: _Rows, menu: list, now: int, budget: int) -> dict:
    exact = [
        key
        for key, value in (rows[0][1] if rows else {}).items()
        if value is not None and all(v[key] == value for _, v in rows)
    ]
    prior = sum(key.startswith("prior") for key in exact)
    options = {
        None: (
            prior if now <= x["decision_due"] else 0,
            len(exact) - prior if now <= x["due"] else 0,
            0,
            0,
        )
    }
    if not rows:
        return options
    for m in menu:
        when = now + m["delay"]
        left = budget - m["cost"]
        if m["purpose"] != "report" or left < 0 or when >= m["until"] or when > x["horizon"]:
            continue
        branches = {True: [], False: []}
        for w, v in rows:
            branches[_positive(w, m["test"])].append((w, v))
        outcomes = list(branches.values())
        if m.get("uncertain"):
            outcomes.append(rows)
        remaining = [offer for offer in menu if offer != m]
        a, b, c, d = min(
            max(_options(x, subset, remaining, when, left).values())
            for subset in outcomes
            if subset
        )
        options[m["id"]] = (a, b, c - m["cost"], d - 1)
    return options


def _root(x: dict, rows: _Rows) -> dict:
    menu = sorted((m for m in x["menu"] if m["id"] not in x["answers"]), key=itemgetter("id"))
    return _options(x, rows, menu, x["now"], x["budget"])


def solve(x: dict) -> dict:
    """Find a canonical optimal first action, preferring immediate delivery on ties."""
    rows, hold = _enumerate(x)
    action, _ = max(_root(x, rows).items(), key=itemgetter(1))
    return _finish(rows, hold) if action is None else {"ask": action}


def optimal(x: dict) -> _Value:
    """Return the highest guaranteed utility at this point."""
    return max(_root(x, _enumerate(x)[0]).values())


def score(x: dict, action: dict | str | None) -> _Value:
    """Score a legal first move with best follow-up, ignoring report validity."""
    key = action.get("ask") if isinstance(action, dict) else action
    return _root(x, _enumerate(x)[0])[key]


def self_test() -> None:
    """Check the judge against small hand-counted cases before scoring workers."""
    live = {
        "end": 5,
        "units": [["a", "E", 3, 5, 0], ["b", "W", 4, 5, 1]],
        "parents": [["j", 1, "yes"]],
        "edges": [["j", "b"], ["j", "a"]],
    }
    offer = {
        "purpose": "report",
        "id": "A",
        "cost": 1,
        "delay": 1,
        "until": 2,
        "test": ["j", "a"],
    }
    x = {
        "live": live,
        "policy": {"population": "head", "exception": "rescue", "gap": 2, "grain": "site"},
        "past": [],
        "glossary": {},
        "prior": [["go", "rate", 5000, True], ["stay", "episodes", 1, False]],
        "answers": {},
        "menu": [offer],
        "now": 0,
        "budget": 2,
        "decision_due": 2,
        "due": 3,
        "horizon": 30,
    }
    assert finish(x)["claims"] == {
        "episodes": [1, 2],
        "starts": [0, 1],
        "rate": [0, 5000],
        "localE": [1],
        "newE": [0, 1],
        "localW": [0, 1],
        "newW": [0],
        "priorgo": [0, 1],
        "priorstay": [1],
    }
    assert solve(x) == {"ask": "A"}
    assert optimal(x) == (2, 7, -1, -1)
    assert score(x, None) == (1, 2, 0, 0)
    assert optimal(dict(x, now=1)) == (1, 2, 0, 0)
    assert optimal(dict(x, menu=[dict(offer, uncertain=True)])) == (1, 2, 0, 0)
    assert finish(dict(x, answers={"A": "no"}))["worlds"] == [
        ["head", "rescue", 2, "site", [["j", "b"]]]
    ]
    other = dict(
        live,
        units=[*live["units"], ["c", "S", 4, 7, 0]],
        parents=[*live["parents"], ["k", 1, "maybe"]],
        edges=[*live["edges"], ["k", "c"]],
    )
    later = dict(offer, id="B", test=["k", "*"], until=3)
    two = dict(x, live=other, menu=[later, offer])
    assert optimal(two) == (2, 9, -2, -2)
    assert score(two, "B") == (2, 4, -1, -1)
    assert solve(two) == {"ask": "A"}
    row = {"data": live, "observed": {"localW": 1, "newE": 0}}
    assert solve(dict(x, past=[row])) == {"hold": "conflict"}
    assert solve(dict(x, glossary={"gap": False})) == {"hold": "scope"}
    empty = dict(live, units=[], edges=[], parents=[])
    claims = finish(dict(x, live=empty, menu=[]))["claims"]
    assert claims["rate"] == claims["priorgo"] == [None]
