"""Independent grader for synthetic browser observations. Standard library only."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PATCH = "43c5d06cf262e03df940766e43fbbe5c9c8cce02"


def check(value, why):
    if not value:
        raise ValueError(why)


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def verify(item, anchor):
    """The external anchor is printed by the capturing job, never trusted from the observations."""
    header = {k: v for k, v in item.items() if k not in ("events", "head")}
    events = item["events"]
    head = digest(dict(header, events=[]))
    for ev in events:
        head = digest([head, ev])
    check(head == item["head"] == anchor, "mixed evidence")
    check(events[-1]["name"] == "incident completed", "unfinished run")

    def all_events(label):
        return [ev for ev in events if ev["name"] == label]

    def one(label):
        found = all_events(label)
        check(len(found) == 1, f"missing or repeated {label}")
        return found[0]

    def parents(rows):
        return [x for x in rows if not x["is_child"]]

    def due(rows):
        return sum(x["amount"] for x in parents(rows))

    for device in "AB":
        one("automatic download " + device)
        check(due(one("starting " + device)["start"]["transactions"]) == 10000, "opening")
    imported = one("distinct local identities")
    left, right = imported["rows"]
    check(
        left["id"] != right["id"] and (left["id"] < right["id"]) == (header["order"] == "first"),
        "ordering",
    )
    for row, origin in zip(imported["rows"], imported["origins"], strict=True):
        raw = json.loads(row["raw_synced_data"])
        check(
            origin["row"] == row["id"]
            and origin["source"]["account"] == row["account"]
            and row["imported_id"] == raw["transactionId"] == "booked-1"
            and row["amount"] == -3000
            and raw["transactionAmount"] == {"amount": "-30.00", "currency": "USD"}
            and not row["notes"]
            and not row["subtransactions"],
            "initial import",
        )
    edits = one("separate edits")
    categories = [x["id"] for x in edits["categories"]]

    def profile(rows):
        buys = [t for t in parents(rows) if t["imported_id"] == "booked-1"]
        children = [t for t in rows if t["is_child"]] + [
            c for r in buys for c in r.get("subtransactions", [])
        ]
        check(all(c["parent_id"] in {x["id"] for x in buys} for c in children), "orphan")
        check(
            all(t["amount"] == -3000 and t["account"] == left["account"] for t in buys),
            "wrong purchase",
        )
        check(len(children) in (0, 2) and len(parents(rows)) == len(buys) + 1, "unexpected row")
        check(all(t["notes"] in (None, "Weekend shop") for t in buys), "wrong note")
        if children:
            check(
                {c["category"]: c["amount"] for c in children}
                == dict(zip(categories, [-2000, -1000], strict=True)),
                "changed split",
            )
        return {
            "balance": due(rows),
            "parents": len(buys),
            "split": bool(children),
            "note": any(t["notes"] for t in buys),
        }

    good = {"balance": 7000, "parents": 1, "split": True, "note": True}
    check(
        profile(edits["a"]) == dict(good, note=False)
        and profile(edits["b"]) == dict(good, split=False),
        "edits",
    )
    merged = one("merged budget")
    before = merged["observed"]["transactions"]
    state = profile(before)
    check(state == profile(merged["a"]) == profile(merged["b"]), "receiver disagreement")
    if item["revision"] == PATCH:
        check(one("native convergence")["result"] == state, "native observation")
        return {"native_patch": state}
    check(state == dict(good, balance=4000, parents=2), "race unobserved")
    msgs = merged["observed"]["changes"]
    writers = {
        x["timestamp"].split("-")[-1]
        for x in msgs
        if x["column"] == "financial_id" and x["value"] == "S:booked-1"
    }
    check(len(writers) == 2, "missing writer")
    old = one("retained fields")
    new = one("with import records")
    check(
        "origins" not in old["input"]
        and new["instrumented"] == dict(old["input"], origins=imported["origins"]),
        "leaking import labels",
    )
    for arm in ("dataforge", "ordinary"):
        check(old["historical"][arm]["decision"] == "hold", "ambiguous edit")
        check(new["answers"][arm]["decision"] == "repair", "missed repair")
        one(arm + " retry and conflicts verified")
    target = [
        dict(t, notes="Weekend shop") if t["id"] == left["id"] else t
        for t in before
        if t["id"] != right["id"]
    ]
    checks = {
        "native merge": 1,
        "ordinary apply": 1,
        "ordinary restored": 1,
        "dataforge apply": 2,
        "dataforge restored": 1,
    }
    checks.update({f"{c} {step}": 1 for c in "ABC" for step in ("reopen", "replay")})
    for name, count in checks.items():
        check(len(all_events(name)) == count, name)
        for ev in all_events(name):
            rows = ev["transactions"]
            check(ev["before"] == digest(before) and ev["actual"] == digest(rows), "wrong journal")
            check(ev["file"] == one("native merge")["file"], "wrong budget")
            restored = name.endswith("restored")
            check(
                profile(rows)
                == profile(ev["receiver"])
                == ev["outcome"]
                == (state if restored else good),
                name,
            )
            if name != "native merge":
                check(rows == (before if restored else target), "collateral change")
    screen = one("account screen")
    check(
        screen["balance"].strip() == "70.00"
        and all(
            value in screen["rows"].splitlines()
            for value in ("Weekend shop", "Food", "General", "10.00", "20.00", "30.00")
        ),
        "account view",
    )
    return {
        "historical": "hold",
        "native_merge": good,
        "ordinary": good,
        "dataforge": good,
        "replay_clients": 3,
        "restored": True,
        "memo": all_events("one writer cleared memo"),
    }


if __name__ == "__main__":
    print(json.dumps(verify(json.loads(Path(sys.argv[1]).read_bytes()), sys.argv[2])))
