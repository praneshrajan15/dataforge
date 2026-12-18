"""Read-only edition lineage. No delivery or decision rights."""

from __future__ import annotations

from typing import Any

from ..ports import digest


def review(view: dict[str, Any], action: str) -> list[dict[str, Any]] | dict[str, Any]:
    if "refused" in view:
        return view
    last: dict[str, Any] = {}
    entries = []
    withdrawn = {d["text"][9:-1] for d in view["papers"] if d["text"].startswith("Withdraw ")}
    for packet, proof, details in view["editions"]:
        t = packet["body"]
        key = t["key"]
        old = last.get(key)
        rule = proof["rule"]
        changes = {
            k: [old["claims"].get(k), values]
            for k, values in proof["claims"].items()
            if old and old["claims"].get(k) != values
        }
        if old:
            old["status"] = "superseded"
        record = dict(
            **details,
            task=t["task"],
            key=key,
            edition=digest(packet),
            previous=t["previous"],
            effective=rule["since"],
            authority=rule["citations"],
            basis=t["basis"],
            status="established" if len(rule["masks"]) == 1 else "disputed",
            changes=changes,
            claims=proof["claims"],
            rule=rule,
            learning=proof["learning"],
            fields=proof["fields"],
            routes=proof["routes"],
            dependencies=proof["evidence"],
            distinction=proof["distinction"],
            alternatives=proof["worlds"],
            questions=proof["unresolved"],
        )
        last[key] = record
        entries.append(record)
    for entry in entries:
        if withdrawn.intersection(entry["authority"]):
            entry["status"] = "retired"
    if action == "v2-changes":
        return [
            {k: e[k] for k in ("task", "previous", "edition", "changes")}
            for e in entries
            if e["previous"] != digest({})
        ]
    if action == "v2-rules":
        return [
            {k: v for k, v in e.items() if k not in ("claims", "alternatives", "changes")}
            for e in entries
        ]
    return entries
