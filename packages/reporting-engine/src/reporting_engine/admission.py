"""Recipient-side contract for synthetic invoice proposals.

Re-evaluate the declared branches using physical rows and exact units before
rendering. A closed invoice mandate also requires independent branch coverage.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .ports import require

ROLES = {"key", "issued", "settled", "gross", "reserve", "exempt"}
TERMS = {"basis", "fields", "scales", "effective", "waiver", "factor"}


def admit(
    grant: dict[str, Any],
    decision: dict[str, Any],
    rows: list[dict[str, Any]],
    history: list[dict[str, Any]],
    documents: list[dict[str, Any]],
) -> None:
    require(grant["family"] == "dated invoice adjustments with exemption", "unapproved meaning")
    rules = decision["rules"]
    require(0 < len(rules) <= 12 and history and rows and decision["proof"], "incomplete proposal")
    require(
        bool(decision["missing"]) == bool(decision["witness"]) == (len(rules) > 1),
        "unexplained alternative",
    )
    require(
        decision["citations"] and set(decision["citations"]) <= {d["id"] for d in documents},
        "unverified citations",
    )
    fields = rules[0]["fields"]
    units = rules[0]["scales"]
    require(
        set(fields) == ROLES
        and len(set(fields.values())) == 6
        and set(units) == {"gross", "reserve"}
        and all(v in (1, 100) for v in units.values()),
        "unapproved binding",
    )
    for rule in rules:
        require(
            rule.keys() == TERMS
            and rule["fields"] == fields
            and rule["scales"] == units
            and type(rule["waiver"]) is bool
            and type(rule["factor"]) is int
            and rule["factor"] in (-1, 0, 1)
            and rule["basis"] in {"issued", "settled"},
            "unapproved operation",
        )
        require(
            date.fromisoformat(rule["effective"]).isoformat() == rule["effective"]
            and rule["effective"].split("-")[0] == grant["period"],
            "outside mandate",
        )
    seen = set()
    values = {}
    for raw in history + rows:
        require(
            set(raw) == set(fields.values()) | ({"reported"} if "reported" in raw else set()),
            "unexpected input",
        )
        item = {k: raw[column] for k, column in fields.items()}
        label = item["key"]
        require(label.isalnum() and label not in seen, "duplicate or unsafe key")
        seen.add(label)
        for k in units:
            q, r = divmod(int(item[k]), units[k])
            require(q >= 0 and not r, "inexact conversion")
            item[k] = q
        require(
            item["exempt"] in ("0", "1")
            and date.fromisoformat(item["issued"]) <= date.fromisoformat(item["settled"]),
            "bad history",
        )
        alternatives = set()
        for rule in rules:
            applies = date.fromisoformat(item[rule["basis"]]) >= date.fromisoformat(
                rule["effective"]
            )
            waived = rule["waiver"] and item["exempt"] == "1"
            adjustment = item["reserve"] * rule["factor"] if applies and not waived else 0
            alternatives.add(item["gross"] + adjustment)
        if "reported" in raw:
            require(alternatives == {int(raw["reported"])}, "inconsistent history")
        else:
            values[label] = [min(alternatives), max(alternatives)]
    require(
        values == decision["values"]
        and all(type(a) is int for pair in decision["values"].values() for a in pair),
        "inconsistent recipient amounts",
    )
    if "interpretation" in grant:
        from .coverage import certify

        certify(grant, decision, rows, history, documents)
