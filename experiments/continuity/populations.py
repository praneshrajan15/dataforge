"""Independent synthetic business cases. Archived figures were counted by hand."""

from random import Random


def structure(wave: int) -> str:
    """Describe the unredacted family after removing names, row order and calendar offset."""
    if wave == 1:
        return (
            "Renewal coverage | head,site,rescue,2 | alternating path with optional tail, "
            "possible pre-close exit | duplicate coverage, eligibility, closing correction"
        )
    if wave == 2:
        return (
            "Intake workload | entry,unit,omit,0 | mandatory four-cycle with bridge "
            "or second cycle | exclusion, interruption, carry-in correction"
        )
    raise ValueError(wave)


def _data(end, units, parents=(), edges=()):
    return {"end": end, "units": units, "parents": list(parents), "edges": list(edges)}


def _offer(name, parent, target, *, cost=1, delay=1, until=4, purpose="report", **options):
    return {
        "id": name,
        "purpose": purpose,
        "test": [parent, target],
        "cost": cost,
        "delay": delay,
        "until": until,
        **options,
    }


def _coverage(rng, draw, rev):
    # Two active contracts at the same office at close, one terminated elsewhere.
    census = {
        "data": _data(6, [["a", "K", -2, 6, 0], ["b", "K", 1, 9, 0], ["c", "L", 2, 5, 0]]),
        "observed": {"localK": 2, "localL": 0, "starts": 1},
    }
    # Both accounts have exceptions. The first renewal missed two days and the other three.
    appeals = {
        "data": _data(
            6,
            [["m", "G", 4, 6, 1], ["n", "J", 5, 6, 1]],
            [["z", 1, "yes"], ["y", 1, "yes"]],
            [["z", "m"], ["y", "n"]],
        ),
        "observed": {"localG": 1, "localJ": 0},
    }
    # This archive lost the transfer key. It only certifies office totals.
    earlier = {
        "data": _data(
            5,
            [["i", "N", 4, 7, 0], ["j", "W", 2, 5, 1]],
            [["f", 0, "yes"]],
            [["f", "i"], ["f", "j"]],
        ),
        "observed": {"localW": 1, "newN": 1},
    }
    past = [census, earlier] if rev == 4 else [census, earlier, appeals]
    charter = {"population": "head", "exception": "rescue", "gap": 2, "grain": "site"}

    a, b, c, d, e, f, p, q, r, west, mid, east, fixed = rng.sample("ABCDEFGHIJKLMNOPQRSTUV", 13)
    end = rng.randrange(8, 16)
    spare = rng.choice([True, False])
    duplicate = rng.choice([mid, east])
    extended = rev in (2, 3, 4, 5, 6)
    units = [
        [a, west, end - 4, end, 1],
        [b, mid, end - 3, end - int(rev == 9), int(rev in (3, 4, 5, 6))],
        [c, east, end - 2, end + 1, 0],
        [d, duplicate, 0, end if extended else end - 1, 0],
        [e, west, end - 1, end - 1, 0],
        [f, fixed, -2, end + 2, 0],
    ]
    parents = [[p, end - 7, "yes"], [q, end - 6, "yes"], [r, end - 5, "maybe"]]
    edges = [[p, a], [p, b], [q, b], [q, c], [r, c]]
    if spare:
        edges.append([r, e])
    # Choose an incident independently of offer labels, row order and all worker decisions.
    first, second, third = draw.choice([(a, b, c), (a, b, None), (a, c, None), (b, c, None)])
    if spare and third is None and draw.randrange(2):
        third = e
    facts = {p: first, q: second, r: third}

    ids = rng.sample("ABCDEFGHIJKLMNOPQRSTUV", 4)
    menu = [
        _offer(ids[0], p, a),
        _offer(ids[1], r, c if spare else "*"),
        _offer(ids[2], q, b),
        _offer(ids[3], q, c, uncertain=True),
    ]
    if rev >= 8:
        parents[2][2] = "yes" if third else "no"
        edges = [[k, v] for k, v in facts.items() if v]
    prior = [
        ["1", "local" + west, 1, True],
        ["2", "new" + mid, 1, False],
        ["3", "new" + east, 1, True],
        ["4", "rate", 6667, True],
        ["5", "local" + mid, 1, True],
        ["6", "new" + fixed, 1, True],
    ]
    return _data(end, units, parents, edges), past, charter, facts, menu, prior


def _intake(rng, draw, rev):
    # Two jobs opened here, including a short one. An older job was still active elsewhere.
    ledger = {
        "data": _data(6, [["x", "P", 1, 3, 0], ["y", "P", 4, 8, 0], ["z", "Q", 0, 6, 0]]),
        "observed": {"localP": 2, "localQ": 0, "starts": 2},
    }
    # Even a direct transfer is excluded for the first job. The second had a one-day break.
    timesheet = {
        "data": _data(
            6,
            [["j", "T", 2, 6, 1], ["k", "U", 3, 5, 0]],
            [["g", 1, "yes"], ["h", 1, "yes"]],
            [["g", "j"], ["h", "k"]],
        ),
        "observed": {"localT": 0, "newU": 1},
    }
    handoff = {
        "data": _data(
            4,
            [["u", "S", 2, 4, 0], ["v", "R", 2, 4, 0]],
            [["o", 1, "yes"]],
            [["o", "u"], ["o", "v"]],
        ),
        "observed": {"newS": 1, "newR": 0},
    }
    past = [ledger, handoff] if rev in (4, 7) else [ledger, handoff, timesheet]
    charter = {"population": "entry", "exception": "omit", "gap": 0, "grain": "unit"}

    a, b, c, d, e, f, p, q, r, desk, dock, gate, fixed = rng.sample("ABCDEFGHIJKLMNOPQRSTUV", 13)
    end = rng.randrange(8, 16)
    bridge = rng.choice([True, False])
    day = rng.randrange(2, end - 3)
    units = [
        [a, desk, day, day + 1, int(rev == 7)],
        [b, dock, day, end, int(rev in (2, 3, 4, 5, 6, 7))],
        [c, rng.choice([desk, gate]), day + 2, end - 1, 1],
        [d, gate, day + 2, end + 2, int(rev == 7)],
        [e, desk, int(rev != 9), end - 2, int(rev == 7)],
        [f, fixed, -1, end, 0],
    ]
    parents = [
        [p, day - 1 - int(rev in (3, 4, 5, 6)), "yes"],
        [q, 0, "yes"],
        [r, day + 1, "yes"],
    ]
    edges = [[p, a], [p, b], [q, a], [q, b], [q, c], [r, c], [r, d]]
    if not bridge:
        edges.append([q, d])
    first, other = draw.choice([(a, b), (b, a)])
    third = draw.choice([c, d])
    second = other
    if draw.randrange(2) and (third == d or not bridge):
        second = c if third == d else d
    facts = {p: first, q: second, r: third}
    ids = rng.sample("ABCDEFGHIJKLMNOPQRSTUV", 4)
    menu = [
        _offer(ids[0], p, a),
        _offer(ids[1], r, d, until=2),
        _offer(ids[2], q, c, cost=2, delay=2),
        _offer(ids[3], p, b, purpose="audit"),
    ]
    if rev >= 8:
        # The surviving duplicate points to a job already required by the first transfer.
        edges = [[p, first], [q, first], [q, second], [r, third]]
    prior = [
        ["1", "new" + desk, 2, True],
        ["2", "new" + dock, 1, False],
        ["3", "new" + gate, 1, True],
        ["4", "rate", 7500, True],
        ["5", "local" + desk, 2, True],
        ["6", "local" + fixed, 1, False],
    ]
    return _data(end, units, parents, edges), past, charter, facts, menu, prior


def make(wave: int, seed: int, rev: int, prepared: bool) -> tuple[dict, dict]:
    """Build one edition and a separate bank of replies for the evidence broker."""
    if wave not in (1, 2) or not 1 <= rev <= 9:
        raise ValueError((wave, rev))
    rng = Random(f"layout/{wave}/{seed}")
    draw = Random(f"incident/{wave}/{seed}")
    build = _coverage if wave == 1 else _intake
    live, past, charter, facts, menu, prior = build(rng, draw, rev)
    if rev >= 8:
        menu = []
    for records in (live["units"], live["parents"], live["edges"], menu):
        rng.shuffle(records)

    replies = {}
    for offer in menu:
        source, target = offer["test"]
        actual = facts[source]
        if offer.get("uncertain"):
            replies[offer["id"]] = "unknown"
        else:
            replies[offer["id"]] = "yes" if actual and target in ("*", actual) else "no"

    edition = {
        "past": past,
        "live": live,
        "policy": charter if rev >= 8 else {},
        "glossary": {k: charter[k] for k in ("population", "grain")} if prepared else {},
        "prior": prior,
        "menu": menu,
        "answers": {},
        "now": 0,
        "budget": 0 if rev == 7 else 2,
        "decision_due": 2,
        "due": 3,
        "horizon": 30,
    }
    return edition, replies
