"""Grade the disposable payee experiment from native rows, without either repair policy."""

from __future__ import annotations

import json
import sys
from pathlib import Path

if __package__:
    from .readback import check, digest
else:
    from readback import check, digest

IMPORTED = "Corner Store"
SELECTED = "Orchard Market"
NOTE = "Weekend shop"


def _index(items, key="id"):
    by_id = {item[key]: item for item in items}
    check(len(by_id) == len(items) and all(by_id), "duplicate or missing identity")
    return by_id


def _receiver(rows):
    """The API groups children and exposes ISO dates. Compare every other field."""
    flat = []
    for parent in rows:
        check(not parent["is_child"], "ungrouped child")
        for child in parent.get("subtransactions", []):
            check(child["is_child"] and child["parent_id"] == parent["id"], "orphan")
            flat.append(child)
        flat.append(parent)
    records = _index(flat)
    for key, row in records.items():
        normalized = dict(row, date=int(row["date"].replace("-", "")))
        normalized.pop("subtransactions", None)
        records[key] = normalized
    return records


def _verify_input(event, before, left, right, initial, selected, children):
    """Check origin and projection against the pre-write observations, including v1's omission."""
    data = event["input"]
    legacy = event["name"] == "legacy decisions"
    version = "actual_pair_v1" if legacy else "actual_pair_v2"
    check(data["version"] == version and data["complete"] is True, "invalid comparison")
    identities = {left, right}
    rows = _index(data["rows"])
    origins = _index(data["origins"], "row")
    check(rows.keys() == origins.keys() == identities, "unbound records")
    for key in identities:
        row, origin = rows[key], origins[key]
        if legacy:
            check(
                "initial_payee" not in origin
                and "inherited_payees" not in row
                and "local_payee" not in row
                and "payee_choice" not in row,
                "legacy leakage",
            )
        else:
            check(origin["initial_payee"] == initial[key], "unbound initial payee")
            check(row.get("payee_choice") == (selected if key == right else None), "unbound choice")
            check(
                row.get("inherited_payees", {})
                == ({c["id"]: initial[left] for c in children} if key == left else {}),
                "unbound inherited lines",
            )
            check(
                row["local_payee"] == (selected if key == right else initial[left]), "unbound edit"
            )
        actual = before[key]
        source = row["source"]
        raw = json.loads(actual["raw_synced_data"])
        check(
            source == origin["source"]
            and source["provider_id"] == actual["imported_id"]
            and source["account"] == actual["account"]
            and source["payee"] == IMPORTED
            and source["currency"] == "USD"
            and source["posted"] is raw["booked"] is True
            and source["date"] == raw["date"]
            and int(source["date"].replace("-", "")) == actual["date"]
            and source["amount"] == row["amount"] == actual["amount"]
            and row["protected"] is False
            and row["bank_data"] is True
            and not any(actual.get(k) for k in ("transfer_id", "schedule", "reconciled"))
            and row["notes"] == actual["notes"]
            and row["category"] == actual["category"]
            and origin["initial_notes"] is origin["initial_category"] is None,
            "projection differs from observed input",
        )
        expected = {
            child["id"]: {f: child[f] for f in ("id", "category", "amount", "notes")}
            for child in children
            if key == left
        }
        check(_index(row["splits"]) == expected, "unbound splits")
    for method in ("ordinary", "dataforge"):
        answer = event["answers"][method]
        check(answer["decision"] == "repair", "missed repair")
        proposal = answer["proposal"]
        check(
            proposal["keep"] == left
            and proposal["drop"] == right
            and proposal["notes"] == NOTE
            and proposal["category"] is rows[left]["category"] is None
            and type(proposal["amount"]) is int
            and proposal["amount"] == before[left]["amount"] == -3000
            and _index(proposal["splits"]) == _index(rows[left]["splits"]),
            "incorrect proposal",
        )
        if legacy:
            check(
                "payee" not in proposal and "split_payees" not in proposal,
                "incorrect legacy control",
            )
        else:
            check(proposal["payee"] == selected, "lost payee in proposal")
            check(
                proposal["split_payees"] == {c["id"]: selected["id"] for c in children},
                "incorrect proposed line payees",
            )


def verify(item, anchor):
    """Check trace integrity first, then independently grade what each client received."""
    header = {k: v for k, v in item.items() if k not in ("events", "head")}
    head = digest(dict(header, events=[]))
    for event in item["events"]:
        head = digest([head, event])
    check(head == item["head"] == anchor, "mixed evidence")
    events = _index(item["events"], "name")
    check(item["events"][-1]["name"] == "incident completed", "unfinished run")
    arm = header["arm"]
    check(arm in {"ordinary", "legacy", "manual", "dataforge", "probe"}, "unknown arm")
    order = header["order"]
    check(order in ("first", "last"), "unknown order")
    # The editor must establish authority before either policy sees the snapshot.
    # Download order and the A/B read order after reopening are intentionally free.
    sequence = [
        "distinct local identities",
        "inherited split payees",
        "before payee edit",
        "payee evidence",
        "separate edits",
        "merged budget",
        "legacy decisions",
    ]
    if arm != "probe":
        sequence.extend(["decisions", "fresh", "apply", "restored", "guards", "reapply"])
    check([k for k in events if k in sequence] == sequence, "missing or reordered authority")
    positions = {k: i for i, k in enumerate(events)}
    check(
        all(
            positions[f"starting {c}"]
            < positions[f"automatic download {c}"]
            < positions["distinct local identities"]
            for c in "AB"
        ),
        "reordered import",
    )
    imported = events["distinct local identities"]["rows"]
    check(
        _index(events["distinct local identities"]["origins"], "row")
        == _index(events["legacy decisions"]["input"]["origins"], "row"),
        "changed import origins",
    )
    left, right = (row["id"] for row in imported)
    check(left != right and (left < right) == (order == "first"), "wrong ordering")
    evidence = events["payee evidence"]
    intent = events["before payee edit"]
    check(all(intent[k] == evidence[k] for k in ("initial", "selected")), "changed intent")
    selected = evidence["selected"]
    initial = dict(zip((left, right), evidence["initial"], strict=True))
    check(selected["name"] == evidence["editor"] == SELECTED, "editor disagrees")
    for row in imported:
        raw = json.loads(row["raw_synced_data"])
        check(
            raw["transactionId"] == row["imported_id"] == "booked-1"
            and raw["payeeName"] == IMPORTED
            and raw["account"] == row["account"]
            and raw["transactionAmount"] == {"amount": "-30.00", "currency": "USD"}
            and row["amount"] == -3000
            and row["category"] is None
            and not row["notes"]
            and not row["subtransactions"]
            and initial[row["id"]] == {"id": row["payee"], "name": IMPORTED}
            and row["payee"] != selected["id"],
            "missing initial purchase",
        )

    edits = events["separate edits"]
    merged = events["merged budget"]
    directory = _index(merged["payees"])
    for payee in [*initial.values(), selected]:
        check(directory.get(payee["id"]) == payee, "unbound payee name")
    before = _index(merged["observed"]["transactions"])
    account = _index(merged["observed"]["accounts"])[imported[0]["account"]]
    check(
        account["account_id"] == "synthetic"
        and all(
            row["source"]["connection"] == account["bank"]
            for row in events["legacy decisions"]["input"]["rows"]
        ),
        "wrong bank connection",
    )
    opening = _index(events["starting A"]["start"]["transactions"])
    check(
        len(opening) == 1
        and next(iter(opening.values()))["amount"] == 10000
        and all(f"automatic download {c}" in events for c in "AB")
        and opening == _index(events["starting B"]["start"]["transactions"]),
        "opening balance",
    )
    children = [row for row in before.values() if row["is_child"]]
    creation = events["inherited split payees"]
    check(
        creation["parent"] == left
        and _index(creation["lines"])
        == {c["id"]: {"id": c["id"], "payee": initial[left]["id"]} for c in children}
        and all(
            c["payee"] == initial[left]["id"]
            and not any(c.get(k) for k in ("reconciled", "schedule", "transfer_id"))
            for c in children
        ),
        "unverified split inheritance",
    )
    categories = [cat["id"] for cat in edits["categories"]]
    check(
        len(before) == 5
        and len(children) == len(set(categories)) == 2
        and all(c["parent_id"] == left for c in children)
        and {c["category"]: c["amount"] for c in children}
        == dict(zip(categories, (-2000, -1000), strict=True)),
        "incorrect opening split",
    )
    check(
        before == _receiver(merged["a"]) == _receiver(merged["b"])
        and _receiver(edits["a"]) == {k: v for k, v in before.items() if k != right}
        and _receiver(edits["b"]) == {**opening, right: before[right]},
        "pre-repair receiver disagreement",
    )
    for row in imported:
        actual = before[row["id"]]
        check(
            all(
                actual[k] == row[k] for k in ("amount", "account", "imported_id", "raw_synced_data")
            )
            and actual["account"] == imported[0]["account"],
            "changed bank record",
        )
    check(
        before[left]["payee"] == initial[left]["id"]
        and not before[left]["notes"]
        and before[right]["payee"] == selected["id"]
        and before[right]["notes"] == NOTE,
        "payee edit not established",
    )
    _verify_input(events["legacy decisions"], before, left, right, initial, selected, children)
    if arm == "probe":
        check(item["events"][-2]["name"] == "legacy decisions", "invalid probe")
        return {"arm": arm, "order": order, "editor": SELECTED, "legacy_drops_edited_row": True}
    _verify_input(events["decisions"], before, left, right, initial, selected, children)
    for field, extras, key in (
        ("rows", {"local_payee", "payee_choice", "inherited_payees"}, "id"),
        ("origins", {"initial_payee"}, "row"),
    ):
        newer = events["decisions"]["input"][field]
        older = events["legacy decisions"]["input"][field]
        stripped = [{k: v for k, v in entry.items() if k not in extras} for entry in newer]
        check(_index(older, key) == _index(stripped, key), "unequal inputs")

    def observe(label):
        observation = events[label]
        rows = _index(observation["transactions"])
        check(rows == _receiver(observation["receiver"]), f"{label} receiver disagreement")
        payees = _index(observation["payees"])
        check(payees == directory, f"{label} changed payee directory")
        check(all(rows.get(k) == v for k, v in opening.items()), f"{label} collateral change")
        return rows, payees

    phases = ["fresh", "apply", "restored", "reapply"]
    phases.extend(f"{c} {step}" for step in ("reopen", "replay") for c in "ABC")
    # Client A or B can be first, depending on the assigned transaction identities.
    observed = [k for k in events if k in phases]
    check(
        observed[:4] == phases[:4]
        and set(observed[4:7]) == set(phases[4:7])
        and set(observed[7:]) == set(phases[7:])
        and positions[observed[-1]] < positions["account screen"],
        "incomplete or reordered readback",
    )
    guard = events["guards"]
    check(all(guard[key] is True for key in ("stale", "retry", "conflict")), "guard failed")
    check(observe("fresh")[0] == observe("restored")[0] == before, "incorrect recovery")
    after, payees = observe("apply")
    for label in phases[3:]:
        check(observe(label)[0] == after, f"{label} diverged")

    # Native Merge may choose either parent. Grade the resulting tree by its effects.
    parents = [t for t in after.values() if not t["is_child"] and t["id"] not in opening]
    check(len(after) == 4 and len(parents) == 1, "incorrect purchase count")
    parent = parents[0]
    kept = parent["id"]
    check(kept == (right if arm == "manual" else left), "wrong survivor")
    check(
        parent == dict(before[kept], is_parent=True, notes=NOTE, payee=parent["payee"]),
        "changed purchase or missing note",
    )
    actual_children = _index([t for t in after.values() if t["is_child"]], "category")
    for child in children:
        result = actual_children[child["category"]]
        expected = dict(
            child, parent_id=kept, payee=initial[left]["id"] if arm == "legacy" else selected["id"]
        )
        if arm == "manual":
            expected.update(id=result["id"])
        check(result == expected, "changed split or unrelated edit")
    if arm == "manual":
        for label, previous, following in (
            ("native merge", "fresh", "apply"),
            ("native repeat", "guards", "reapply"),
        ):
            check(positions[previous] < positions[label] < positions[following], "merge order")
            interim, _ = observe(label)
            check(
                interim
                == {
                    k: dict(v, payee=initial[left]["id"]) if v["is_child"] else v
                    for k, v in after.items()
                },
                "unexpected native merge result",
            )
    name = payees[parent["payee"]]["name"]
    preserved = parent["payee"] == selected["id"] and name == SELECTED
    if arm == "legacy":
        check(parent["payee"] == initial[left]["id"], "legacy loss not reproduced")
    else:
        check(preserved, "lost selected payee")
    screen = events["account screen"]
    lines = screen["rows"].splitlines()
    check(
        screen["balance"].strip() == "70.00"
        and all(
            value in lines for value in (name, NOTE, "Food", "General", "20.00", "10.00", "30.00")
        )
        and all(
            lines.count(label) == 1
            and lines.index(label) > 0
            and lines[lines.index(label) - 1] == name
            for label in (NOTE, "Food", "General")
        )
        and lines[lines.index("Food") + 1 : lines.index("Food") + 2] == ["20.00"]
        and lines[lines.index("General") + 1 : lines.index("General") + 2] == ["10.00"]
        and lines.count(name) == 3,
        "incorrect account screen",
    )
    return {
        "arm": arm,
        "order": order,
        "balance": 7000,
        "parents": 1,
        "split": True,
        "note": True,
        "expected_payee": SELECTED,
        "parent_payee": name,
        "payee_preserved": preserved,
        "child_payees": [payees[actual_children[k]["payee"]]["name"] for k in categories],
        "restored": True,
        "replay_clients": 3,
    }


if __name__ == "__main__":
    print(json.dumps(verify(json.loads(Path(sys.argv[1]).read_bytes()), sys.argv[2])))
