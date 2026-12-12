"""Synthetic USD evidence generator. Grading expectations live outside the snapshot."""

import json
from copy import deepcopy
from pathlib import Path


def cases():
    return json.loads(Path(__file__).with_name("cases.json").read_bytes())["cases"]


def sample(name="split-note", instrumented=True):
    source = {
        "account": "checking",
        "connection": "link-1",
        "provider_id": "booked-1",
        "amount": -3000,
        "currency": "USD",
        "date": "2026-12-12",
        "payee": "Corner Store",
        "posted": True,
    }
    if name == "pending":
        source["posted"] = False
    base = "Bank memo" if name == "explicit-clear" else None
    a, b = (
        {
            "id": x,
            "source": deepcopy(source),
            "amount": -3000,
            "notes": base,
            "category": None,
            "splits": [],
            "protected": False,
            "bank_data": name != "file-copy",
        }
        for x in "ab"
    )
    if name == "another-purchase":
        b["source"]["provider_id"] = "booked-2"
    if name == "other-account":
        b["source"]["account"] = "savings"
    rows = [a] if name == "single" else [a, b]
    result = {"version": "actual_pair_v1", "complete": name != "missing-history", "rows": rows}
    if instrumented:
        result["origins"] = [
            {
                "row": row["id"],
                "source": deepcopy(row["source"]),
                "initial_notes": base,
                "initial_category": None,
            }
            for row in rows
        ]
        if name in ("manual-copy", "missing-origin", "file-copy"):
            result["origins"].pop()
        if name == "link-changed":
            result["origins"][0]["source"]["connection"] = "earlier"
    if name in ("split-note", "two-splits", "broken-total"):
        a["splits"] = [
            {"id": "c", "category": "Groceries", "amount": -2000, "notes": None},
            {"id": "d", "category": "Household", "amount": -1000, "notes": None},
        ]
    if name == "two-splits":
        b["splits"] = [
            {"id": "e", "category": "Groceries", "amount": -2500, "notes": None},
            {"id": "f", "category": "Household", "amount": -500, "notes": None},
        ]
    if name == "broken-total":
        a["splits"][0]["amount"] += 1
    if name in ("same-note", "two-notes", "split-note"):
        b["notes"] = "Weekend shop"
    if name == "same-note":
        a["notes"] = b["notes"]
    if name == "two-notes":
        a["notes"] = "For Sam"
    if name == "explicit-clear":
        a["notes"] = None
    if name in ("reconciled", "transfer"):
        a["protected"] = True
    return result
