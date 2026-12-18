"""Check completeness for the signed, closed invoice vocabulary.

This side of the trust boundary imports neither the text reader nor the search
engine. Each active document must be accounted for in full. Prior amounts are
constraints on a finite set of possible physical schemas and adjustment laws.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from itertools import product
from typing import Any

from .ports import require, wire

_ROLES = ("key", "issued", "settled", "gross", "reserve", "exempt")
_CLOCKS = ("issued", "settled")
_EVENTS = {
    "Use the invoice date for this adjustment.": "issued",
    "The settlement date governs the adjustment.": "settled",
}
_QUESTION = {
    "basis": "Which event determines applicability, invoice issue or settlement?",
    "factor": "How is the reserve applied to the gross amount?",
    "waiver": "Does an exemption preserve the unadjusted amount?",
}
_NOTICE = re.compile(
    r"For reference only\. Office closed on "
    r"(?:Mondays|Tuesdays|Wednesdays|Thursdays|Fridays|Saturdays|Sundays)\."
)


def _calendar(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _inventory(docs: list[dict[str, Any]]) -> tuple[str, tuple[Any, ...], list[dict[str, Any]]]:
    dates, clocks, fragments = set(), set(), []
    require(len(docs) <= 64 and len({d["id"] for d in docs}) == len(docs), "document inventory")
    for doc in docs:
        text = doc["text"]
        effective = re.fullmatch(
            r"The adjustment is effective from ([0-9]{4}-[0-9]{2}-[0-9]{2})\.", text
        )
        if effective and _calendar(effective[1]):
            dates.add(effective[1])
            role = "effective"
        elif text in _EVENTS:
            clocks.add(_EVENTS[text])
            role = "basis"
        elif _NOTICE.fullmatch(text):
            continue
        else:
            raise ValueError(
                "Owner review required for an unsupported invoice clause or attachment"
            )
        fragments.append({"id": doc["id"], "fragment": 1, "text": text, "supports": [role]})
    require(len(dates) == 1 and len(clocks) <= 1, "missing or contradictory invoice terms")
    return dates.pop(), tuple(sorted(clocks)) or _CLOCKS, fragments


def _schemas(rows: list[dict[str, Any]]) -> Iterator[tuple[dict[str, str], dict[str, int]]]:
    # Enumerate by column type, then reject impossible joins of roles and scales.
    columns = {k: [r[k] for r in rows] for k in rows[0]}
    require(
        len(columns) == 6
        and "reported" not in columns
        and all(type(v) is str for column in columns.values() for v in column),
        "physical columns",
    )
    keys = [k for k, values in columns.items() if len(set(values)) == len(rows) and all(values)]
    dates = [k for k, values in columns.items() if all(map(_calendar, values))]
    amounts = [
        (k, unit)
        for k, values in columns.items()
        for unit in (1, 100)
        if all(re.fullmatch("[0-9]{1,14}", v) and int(v) % unit == 0 for v in values)
    ]
    flags = [k for k, values in columns.items() if set(values) <= {"0", "1"}]
    for key, first, last, (g, gross), (r, reserve), flag in product(
        keys, dates, dates, amounts, amounts, flags
    ):
        names = (key, first, last, g, r, flag)
        if len(set(names)) == 6 and all(row[first] <= row[last] for row in rows):
            yield dict(zip(_ROLES, names, strict=True)), {"gross": gross, "reserve": reserve}


def _coefficients(clock: str, sign: int, waived: bool) -> list[int]:
    return [
        0 if (waived and flag) or (phase < (2 if clock == "issued" else 1)) else sign
        for phase in range(3)
        for flag in (0, 1)
    ]


def _index(row: dict[str, Any], cut: str) -> int:
    return 2 * (int(row["issued"] >= cut) + int(row["settled"] >= cut)) + int(row["exempt"])


def _possible(
    rows: list[dict[str, Any]], past: list[dict[str, Any]], cut: str, clocks: tuple[Any, ...]
) -> tuple[Any, ...]:
    # Deduplicate functions, including the many encodings of a zero adjustment.
    laws: dict[tuple[int, ...], tuple[str, int, bool]] = {}
    for clock, factor, waiver in product(clocks, (-1, 0, 1), (False, True)):
        laws.setdefault(tuple(_coefficients(clock, factor, waiver)), (clock, factor, waiver))
    examined = 0
    surviving = []
    for fields, units in _schemas(rows + past):
        examined += len(laws)
        viable = set(laws)
        for row in past:
            record = {k: row[h] for k, h in fields.items()}
            gross = int(record["gross"]) // units["gross"]
            reserve = int(record["reserve"]) // units["reserve"]
            idx = _index(record, cut)
            delta = int(row["reported"]) - gross
            viable = {v for v in viable if v[idx] * reserve == delta}
        if viable:
            surviving.append((fields, units, viable))
    require(len(surviving) == 1, "history must establish a unique admissible binding")
    fields, units, viable = surviving[0]
    disputed = [
        name
        for i, name in enumerate(("basis", "factor", "waiver"))
        if len({laws[v][i] for v in viable}) > 1
    ]
    return fields, units, viable, examined, disputed


def _question(d: dict[str, Any], cut: str, viable: set[Any], disputed: list[Any]) -> None:
    if not disputed:
        require(d["witness"] == {} and d["missing"] == "", "unexpected ambiguity")
        return
    w = d["witness"]
    require(
        d["missing"] in (_QUESTION[disputed[0]], disputed[0])
        and isinstance(w, dict)
        and set(w) == set(_ROLES) - {"key"},
        "missing invoice question",
    )
    require(
        all(type(w[k]) is str and _calendar(w[k]) for k in _CLOCKS)
        and w["issued"] <= w["settled"]
        and all(type(w[k]) is int and 0 <= w[k] < 10**14 for k in ("gross", "reserve", "exempt"))
        and w["exempt"] < 2
        and w["reserve"] > 0,
        "invalid witness",
    )
    require(len({v[_index(w, cut)] for v in viable}) > 1, "uninformative witness")


def certify(
    grant: dict[str, Any],
    d: dict[str, Any],
    rows: list[dict[str, Any]],
    past: list[dict[str, Any]],
    docs: list[dict[str, Any]],
) -> None:
    """Prove that the reported alternatives cover every law in the closed mandate.

    Call after checking the declared branches and amounts against the actual rows.
    The recipient checks the complete inventory regardless of submitted citations.
    """
    require(
        grant["interpretation"] == "invoice-closed-v1" and not grant.get("glossary"),
        "unsupported invoice vocabulary",
    )
    require(
        set(d) == {"rules", "values", "citations", "missing", "witness", "proof"}
        and type(d["rules"]) is list
        and type(d["citations"]) is list,
        "certificate shape",
    )
    require(
        all("reported" not in row for row in rows)
        and all(
            type(row.get("reported")) is str and re.fullmatch(r"-?[0-9]{1,15}", row["reported"])
            for row in past
        ),
        "unauthorized history",
    )
    cut, clocks, fragments = _inventory(docs)
    cited = set(d["citations"])
    require(
        len(cited) == len(d["citations"]) and {f["id"] for f in fragments} <= cited,
        "uncited invoice term",
    )
    fields, units, viable, examined, disputed = _possible(rows, past, cut, clocks)
    vectors = []
    for rule in d["rules"]:
        require(
            rule["effective"] == cut
            and rule["basis"] in clocks
            and rule["fields"] == fields
            and wire(rule["scales"]) == wire(units),
            "unsupported source interpretation",
        )
        vectors.append(_coefficients(rule["basis"], rule["factor"], rule["waiver"]))
    require(
        len(vectors) == len(viable) and set(map(tuple, vectors)) == viable,
        "omitted or extra invoice alternatives",
    )
    _question(d, cut, viable, disputed)
    minimal = {"historical_keys": sorted(row[fields["key"]] for row in past)}
    full = dict(
        minimal,
        examined=examined,
        disputed=disputed,
        fragments=fragments,
        domain="Issue precedes or equals settlement. One inclusive cutover. Exact integral amounts.",
        regions=["both earlier", "only settlement active", "both active"],
        coefficient_order=["ordinary", "exempt"],
        reserve_coefficients=vectors,
    )
    require(wire(d["proof"]) in (wire(minimal), wire(full)), "unsupported invoice explanation")
