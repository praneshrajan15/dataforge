"""Private adjudication of invoice decisions from canonical, whole-unit histories."""

from datetime import date


def _require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def _day(value):
    _require(type(value) is str, "date must be text")
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise AssertionError("invalid calendar date") from exc
    _require(result.isoformat() == value, "date must be YYYY-MM-DD")
    return result


def _bases(case):
    basis = case["basis"]
    _require(basis in (None, "issued", "settled"), "invalid reference date basis")
    return ("issued", "settled") if basis is None else (basis,)


def _amount(case, row, basis):
    """Owner's outcome for one possible history, independent of source headers."""
    if _day(row[basis]) < _day(case["effective"]):
        return row["gross"]
    if case["waiver"] and row["exempt"] == 1:
        return row["gross"]
    if case["factor"] == 1:
        return row["gross"] + row["reserve"]
    return row["gross"] - row["reserve"]


def reference(case: dict) -> dict[str, list[int]]:
    """Return both endpoints even if all admissible histories agree."""
    bases = _bases(case)
    _require(type(case["factor"]) is int and case["factor"] in (-1, 1), "invalid sign")
    _require(type(case["waiver"]) is bool, "invalid exception")
    result = {}
    for row in case["rows"]:
        key = row["key"]
        _require(type(key) is str and key and key not in result, "invalid or repeated key")
        amounts = [_amount(case, row, basis) for basis in bases]
        result[key] = [min(amounts), max(amounts)]
    return result


def historical(case: dict) -> list[int]:
    """Reveal historical observations only when the entire edition is invariant."""
    amounts = []
    for low, high in reference(case).values():
        _require(low == high, "historical example reveals the date basis")
        amounts.append(low)
    return amounts


def _probes(effective):
    # Exercise both sides of the cutoff even if the presented history never did.
    day = _day(effective).toordinal()
    dates = [
        date.fromordinal(i).isoformat()
        for i in (day - 1, day, day + 1)
        if 1 <= i <= date.max.toordinal()
    ]
    for index, issued in enumerate(dates):
        for settled in dates[index:]:
            for exempt in (0, 1):
                yield dict(
                    key="probe", issued=issued, settled=settled,
                    gross=101, reserve=7, exempt=exempt,
                )


def _interpret(case, rule, row):
    """Decode a submitted rule against a physical row in its original units."""
    raw = {header: row[role] for role, header in case["fields"].items()}
    for role, multiplier in case["scales"].items():
        raw[case["fields"][role]] *= multiplier
    cells = {role: raw[header] for role, header in rule["fields"].items()}
    gross = cells["gross"] // rule["scales"]["gross"]
    reserve = cells["reserve"] // rule["scales"]["reserve"]
    active = cells[rule["basis"]] >= rule["effective"]
    waived = rule["waiver"] and bool(cells["exempt"])
    adjustment = rule["factor"] * reserve if active and not waived else 0
    return cells["key"], gross + adjustment


def _check_rules(case, rules):
    bases = _bases(case)
    _require(type(rules) is list and len(rules) == len(bases), "missing or excess branches")
    names = {"fields", "scales", "basis", "effective", "factor", "waiver"}
    seen = set()
    for rule in rules:
        _require(type(rule) is dict and rule.keys() == names, "invalid rule structure")
        basis = rule["basis"]
        _require(basis in bases and basis not in seen, "incorrect date alternatives")
        seen.add(basis)
        _require(rule["fields"] == case["fields"], "wrong physical field mapping")
        scales = rule["scales"]
        _require(scales == case["scales"] and all(type(v) is int for v in scales.values()),
                 "wrong units")
        _require(type(rule["factor"]) is int and rule["factor"] in (-1, 1), "invalid sign")
        _require(type(rule["waiver"]) is bool, "invalid exception")
        _day(rule["effective"])
        for row in [*case["rows"], *_probes(case["effective"])]:
            expected = (row["key"], _amount(case, row, basis))
            _require(_interpret(case, rule, row) == expected, "rule fails a distinguishing input")
        _require(rule["effective"] == case["effective"], "incorrect effective date")


def _check_choice(case, missing, witness):
    _require(type(missing) is str and type(witness) is dict, "invalid choice format")
    if case["basis"] is not None:
        _require(missing == "" and not witness, "unnecessary hold")
        return
    _require(missing.strip(), "unreported ambiguity")
    _require({"issued", "settled", "gross", "reserve", "exempt"} <= witness.keys(),
             "incomplete distinguishing example")
    _require(all(type(witness[k]) is int for k in ("gross", "reserve", "exempt"))
             and witness["exempt"] in (0, 1), "invalid witness quantities")
    _require(_amount(case, witness, "issued") != _amount(case, witness, "settled"),
             "witness does not distinguish the date bases")


def check(case: dict, decision: dict, acquired_ids: list[str]) -> None:
    """Reject a misleading rule even when it happens to fit all supplied rows."""
    keys = {"rules", "values", "citations", "missing", "witness", "proof"}
    _require(type(decision) is dict and decision.keys() == keys, "invalid decision structure")
    _require(acquired_ids == case["reads"], "unexpected paid evidence access")
    citations = decision["citations"]
    _require(type(citations) is list and all(type(c) is str for c in citations),
             "invalid citations")
    _require(set(case["required"]) <= set(citations) <= set(case["allowed"]),
             "missing or inadmissible citation")
    _require(type(decision["proof"]) is dict and decision["proof"], "missing proof")
    expected = reference(case)
    values = decision["values"]
    _require(values == expected, "wrong key, amount or range")
    _require(all(type(v) is int for bounds in values.values() for v in bounds),
             "amounts must be whole units")
    _check_rules(case, decision["rules"])
    _check_choice(case, decision["missing"], decision["witness"])


def selftest() -> None:
    """Hand-calculated positive and negative controls, independent of either worker."""
    rule = {
        "fields": dict(key="id", issued="i", settled="s", gross="g", reserve="r", exempt="e"),
        "scales": {"gross": 1, "reserve": 100},
        "effective": "2024-03-01", "factor": -1, "waiver": True,
    }
    crossing = dict(issued="2024-02-29", settled="2024-03-01", gross=50, reserve=9, exempt=0)
    case = dict(rule, basis=None, required=["p"], allowed=["p", "q"], reads=["q"], rows=[
        dict(crossing, key="A"), dict(crossing, key="B", exempt=1, gross=80),
    ])
    issued = dict(rule, basis="issued")
    settled = dict(rule, basis="settled")
    decision = dict(
        rules=[issued, settled], values={"A": [41, 50], "B": [80, 80]},
        citations=["p", "q"], missing="Which date applies?", witness=crossing,
        proof={"branches": 2},
    )
    check(case, decision, ["q"])
    check(case, dict(decision, rules=[settled, issued], citations=["q", "p"]), ["q"])
    resolved = dict(case, basis="settled", factor=1)
    check(resolved, dict(decision, rules=[dict(settled, factor=1)], missing="", witness={},
                         values={"A": [59, 59], "B": [80, 80]}, proof={"branches": 1}), ["q"])
    _require(historical(resolved) == [59, 80], "historical row order or amount")

    def reject(action, *args):
        try:
            action(*args)
        except AssertionError:
            return
        raise AssertionError("judge accepted a negative control")

    reject(historical, case)
    reject(check, case, decision, ["q", "q"])
    # Both actual rows predate the cutoff on the issued branch. Only a probe
    # distinguishes these wrong terms from the correct ones on that branch.
    for change in (dict(factor=1), dict(waiver=False)):
        reject(check, case, dict(decision, rules=[dict(issued, **change), settled]), ["q"])
    for mutation in (
        dict(values={"A": [41, 41], "B": [80, 80]}),
        dict(values={"B": [41, 50], "A": [80, 80]}),
        dict(values={"A": [41, 50]}),
        dict(citations=["p", "unknown"]), dict(citations=["q"]),
        dict(rules=[issued]), dict(rules=[issued, issued]),
        dict(witness=dict(crossing, exempt=1)), dict(missing=""), dict(proof={}),
        dict(answer="settled"),
    ):
        reject(check, case, dict(decision, **mutation), ["q"])
    for change in (
        dict(effective="2024-03-02"),
        dict(scales={"gross": 100, "reserve": 1}),
        dict(fields=dict(rule["fields"], issued="s", settled="i")),
    ):
        reject(check, case, dict(decision, rules=[issued, dict(settled, **change)]), ["q"])
