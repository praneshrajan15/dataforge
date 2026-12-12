"""Synthetic controls for the independent browser grader. Do not count these as app trials."""

import json
from copy import deepcopy

import pytest

from scripts.ci.actual.payee_readback import verify
from scripts.ci.actual.readback import digest


def _seal(trace):
    """Give each semantic control its own test digest. A stale digest would fail too early."""
    head = digest({k: [] if k == "events" else v for k, v in trace.items() if k != "head"})
    for event in trace["events"]:
        head = digest([head, event])
    trace["head"] = head
    return head


def _control(arm="dataforge"):
    selected = {"id": "orchard", "name": "Orchard Market"}
    initial = [{"id": k, "name": "Corner Store"} for k in ("one", "two")]
    directory = [*initial, selected]
    source = {
        "account": "checking",
        "connection": "demo",
        "provider_id": "booked-1",
        "amount": -3000,
        "date": "2026-12-12",
        "currency": "USD",
        "posted": True,
        "payee": "Corner Store",
    }
    raw = json.dumps(
        {
            "account": "checking",
            "date": "2026-12-12",
            "booked": True,
            "transactionId": "booked-1",
            "payeeName": "Corner Store",
            "transactionAmount": {"amount": "-30.00", "currency": "USD"},
        }
    )
    blank = {
        "is_child": False,
        "is_parent": False,
        "date": 20261212,
        "notes": None,
        "category": None,
    }
    opening = dict(blank, id="opening", amount=10000)
    purchase = dict(
        blank, account="checking", imported_id="booked-1", amount=-3000, raw_synced_data=raw
    )
    first = dict(purchase, id="a", payee="one")
    second = dict(purchase, id="b", payee="two")
    split = dict(first, is_parent=True)
    edited = dict(second, notes="Weekend shop", payee="orchard")
    parts = [
        {"id": cat, "category": cat, "amount": amount, "notes": None}
        for cat, amount in (("Food", -2000), ("General", -1000))
    ]
    children = [
        dict(part, is_child=True, date=20261212, parent_id="a", payee="one") for part in parts
    ]
    before = [opening, split, edited, *children]

    def api(rows):
        parents = [
            dict(t, date="2026-12-12", subtransactions=[]) for t in rows if not t["is_child"]
        ]
        for t in rows:
            if t["is_child"]:
                parent = next(p for p in parents if p["id"] == t["parent_id"])
                parent["subtransactions"].append(dict(t, date="2026-12-12"))
        return parents

    trace = {"arm": arm, "order": "first", "events": []}

    def record(name, **values):
        trace["events"].append(deepcopy(dict(name=name, **values)))

    for c in "AB":
        record("starting " + c, start={"transactions": [opening]})
        record("automatic download " + c)
    record("distinct local identities", rows=api([first, second]))
    record(
        "inherited split payees",
        parent="a",
        lines=[{"id": c["id"], "payee": "one"} for c in children],
    )
    record("before payee edit", initial=initial, selected=selected)
    record("payee evidence", initial=initial, selected=selected, editor="Orchard Market")
    record(
        "separate edits",
        a=api([opening, split, *children]),
        b=api([opening, edited]),
        categories=parts,
    )
    record(
        "merged budget",
        observed={
            "transactions": before,
            "accounts": [{"id": "checking", "bank": "demo", "account_id": "synthetic"}],
        },
        a=api(before),
        b=api(before),
        payees=directory,
    )
    snapshot = {"version": "actual_pair_v1", "complete": True, "rows": [], "origins": []}
    for row in (split, edited):
        snapshot["rows"].append(
            {
                "id": row["id"],
                "source": source,
                "notes": row["notes"],
                "protected": False,
                "bank_data": True,
                "amount": -3000,
                "category": None,
                "splits": parts if row == split else [],
            }
        )
        snapshot["origins"].append(
            {"row": row["id"], "source": source, "initial_notes": None, "initial_category": None}
        )
    trace["events"][4]["origins"] = deepcopy(snapshot["origins"])
    proposal = {
        "keep": "a",
        "drop": "b",
        "notes": "Weekend shop",
        "amount": -3000,
        "splits": parts,
        "category": None,
    }
    answers = {
        method: {"decision": "repair", "proposal": proposal} for method in ("ordinary", "dataforge")
    }
    record("legacy decisions", input=snapshot, answers=answers)
    if arm == "probe":
        record("incident completed")
        return trace
    snapshot["version"] = "actual_pair_v2"
    snapshot["rows"][1]["payee_choice"] = selected
    snapshot["rows"][0]["inherited_payees"] = {c["id"]: initial[0] for c in children}
    for i, payee in enumerate(initial):
        snapshot["rows"][i]["local_payee"] = selected if i else payee
        snapshot["origins"][i]["initial_payee"] = payee
    proposal["payee"] = selected
    proposal["split_payees"] = {c["id"]: selected["id"] for c in children}
    record("decisions", input=snapshot, answers=answers)
    surviving = initial[0] if arm == "legacy" else selected
    corrected = [dict(c, payee=surviving["id"]) for c in children]
    if arm == "manual":
        interim = [
            opening,
            dict(edited, is_parent=True),
            *[dict(c, parent_id="b") for c in children],
        ]
        after = [
            opening,
            dict(edited, is_parent=True),
            *[dict(c, parent_id="b") for c in corrected],
        ]
    else:
        after = [opening, dict(split, payee=surviving["id"], notes=edited["notes"]), *corrected]
    phases = ["fresh", "apply", "restored", "reapply"]
    phases.extend(f"{c} {step}" for step in ("reopen", "replay") for c in "BAC")
    for phase in phases:
        if phase == "reapply":
            record("guards", stale=True, retry=True, conflict=True)
        if phase in ("apply", "reapply") and arm == "manual":
            record(
                "native merge" if phase == "apply" else "native repeat",
                transactions=interim,
                receiver=api(interim),
                payees=directory,
            )
        rows = before if phase in ("fresh", "restored") else after
        record(phase, transactions=rows, receiver=api(rows), payees=directory)
    record(
        "account screen",
        balance="70.00",
        rows=f"{surviving['name']}\nWeekend shop\n{surviving['name']}\nFood\n20.00\n{surviving['name']}\nGeneral\n10.00\n30.00",
    )
    record("incident completed")
    return trace


@pytest.mark.parametrize("arm", ["dataforge", "ordinary", "manual", "legacy", "probe"])
def test_payee_readback_distinguishes_controls(arm):
    trace = _control(arm)
    result = verify(trace, _seal(trace))
    if arm == "probe":
        assert result["legacy_drops_edited_row"] and "restored" not in result
    else:
        assert result["payee_preserved"] is (arm != "legacy")
        assert result["child_payees"] == [result["parent_payee"]] * 2


@pytest.mark.parametrize(
    "damage",
    [
        "edit",
        "late authority",
        "hidden category",
        "changed origin",
        "proposal category",
        "inherited line",
        "missing line plan",
        "stale split",
        "choice",
        "bank",
        "legacy projection",
        "proposal",
        "parent",
        "note",
        "split",
        "collateral",
        "undo",
        "missing reader",
        "receiver",
        "directory",
        "screen",
        "misplaced name",
        "swapped amounts",
        "stale",
        "wrong digest",
    ],
)
def test_payee_readback_rejects_false_completion(damage):
    trace = _control()
    events = {e["name"]: e for e in trace["events"]}
    if damage == "edit":
        events["payee evidence"]["editor"] = "Corner Store"
    elif damage == "late authority":
        trace["events"].remove(events["payee evidence"])
        trace["events"].insert(-1, events["payee evidence"])
    elif damage == "hidden category":
        events["distinct local identities"]["rows"][1]["category"] = "Expenses"
    elif damage == "changed origin":
        events["distinct local identities"]["origins"][1]["initial_notes"] = "secret"
    elif damage == "proposal category":
        events["decisions"]["answers"]["ordinary"]["proposal"]["category"] = "Coffee"
    elif damage == "inherited line":
        events["inherited split payees"]["lines"][1]["payee"] = "two"
    elif damage == "missing line plan":
        events["decisions"]["answers"]["dataforge"]["proposal"]["split_payees"].clear()
    elif damage == "stale split":
        for e in events.values():
            if "transactions" in e and e["name"] not in ("fresh", "restored"):
                e["transactions"][2]["payee"] = "one"
                e["receiver"][1]["subtransactions"][0]["payee"] = "one"
    elif damage == "choice":
        del events["decisions"]["input"]["rows"][1]["payee_choice"]
    elif damage == "bank":
        events["merged budget"]["observed"]["accounts"][0]["bank"] = "unrelated"
    elif damage == "legacy projection":
        events["legacy decisions"]["input"]["rows"][1]["notes"] = None
    elif damage == "proposal":
        events["decisions"]["answers"]["ordinary"]["proposal"]["drop"] = "a"
    elif damage in ("parent", "note", "split", "collateral"):
        for e in events.values():
            if "transactions" not in e or e["name"] in ("fresh", "restored"):
                continue
            for copies in (e["transactions"], e["receiver"]):
                if damage == "parent":
                    copies[1]["payee"] = "one"
                elif damage == "note":
                    copies[1]["notes"] = None
                elif damage == "split":
                    (copies[2:] or copies[1]["subtransactions"])[0]["amount"] = -1500
                else:
                    copies[0]["notes"] = "Not authorized"
    elif damage == "undo":
        events["restored"]["receiver"][2]["payee"] = "two"
        events["restored"]["transactions"][2]["payee"] = "two"
    elif damage == "missing reader":
        trace["events"].remove(events["C reopen"])
    elif damage == "receiver":
        events["C replay"]["receiver"][1]["payee"] = "one"
    elif damage == "directory":
        events["B reopen"]["payees"][-1]["name"] = "Corner Store"
    elif damage == "screen":
        events["account screen"]["rows"] = (
            "Corner Store\n"
            + events["account screen"]["rows"].replace("Orchard Market\n", "")
            + "\nOrchard Market"
        )
    elif damage == "misplaced name":
        screen = events["account screen"]
        screen["rows"] = (
            screen["rows"].replace("Orchard Market\nFood", "Corner Store\nFood")
            + "\nOrchard Market"
        )
    elif damage == "swapped amounts":
        screen = events["account screen"]
        screen["rows"] = (
            screen["rows"]
            .replace("Food\n20.00", "Food\n10.00")
            .replace("General\n10.00", "General\n20.00")
        )
    elif damage == "stale":
        events["guards"]["stale"] = False
    anchor = _seal(trace)
    with pytest.raises(ValueError):
        verify(trace, "unrelated" if damage == "wrong digest" else anchor)
