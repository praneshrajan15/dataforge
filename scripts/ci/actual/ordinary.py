"""An independent conservative native policy on the same normalized evidence."""

from datetime import date


def ordinary(s):
    no = ("hold", None)
    rows = s["rows"]
    keys = []
    for t in rows:
        k = t["source"]
        parts = t["splits"]
        keys.extend([t["id"], *[c["id"] for c in parts]])
        try:
            if date.fromisoformat(k["date"]).isoformat() != k["date"]:
                return no
        except ValueError:
            return no
        if (
            t["protected"]
            or not s["complete"]
            or not t["bank_data"]
            or not k["posted"]
            or k["amount"] != t["amount"]
            or parts
            and (len(parts) < 2 or t["category"] or sum(c["amount"] for c in parts) != k["amount"])
        ):
            return no
    if len(keys) != len(set(keys)):
        return no
    if len({(t["source"]["account"], t["source"]["provider_id"]) for t in rows}) == len(rows):
        return "keep", None
    imports = {r["row"]: r for r in s.get("origins") or []}
    if len(imports) != 2 or {t["id"] for t in rows} != set(imports):
        return no
    changes = set()
    classified = []
    for t in rows:
        start = imports[t["id"]]
        if (
            start["source"] != t["source"]
            or t["source"] != rows[0]["source"]
            or start["initial_category"]
            or start["initial_notes"] != imports[rows[0]["id"]]["initial_notes"]
        ):
            return no
        if t["notes"] != start["initial_notes"]:
            changes.add(t["notes"])
        if t["splits"] or t["category"]:
            classified.append(t)
    if len(classified) > 1 or len(changes) > 1 or None in changes:
        return no
    note = next(iter(changes), rows[0]["notes"])
    kept = classified[0] if classified else min(rows, key=lambda r: (r["notes"] != note, r["id"]))
    other = next(t for t in rows if t != kept)
    return "repair", {
        "keep": kept["id"],
        "drop": other["id"],
        "notes": note,
        "category": kept["category"],
        "splits": kept["splits"],
        "amount": kept["amount"],
    }
