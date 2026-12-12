"""Independent plain Python baseline. Inputs share the validated snapshot schema."""


def native(snapshot):
    """Use conservation and per-term capacity bounds, with no solver or DataForge calls."""
    terms = snapshot["terms"]
    payments = snapshot["payments"]
    paid = {t["term"]: 0 for t in terms}
    total = snapshot["gross"]
    if not snapshot["complete"]:
        return "held", "incomplete", {}
    if len(paid) != len(terms) or len({p["reference"] for p in payments}) != len(payments):
        return "held", "duplicate_identity", {}
    if (
        sum(t["amount"] for t in terms) != total
        or any(t["paid"] + t["due"] != t["amount"] for t in terms)
        or snapshot["invoice_due"] != snapshot["ledger_due"]
        or total != snapshot["invoice_due"] + sum(p["amount"] for p in payments)
    ):
        return "held", "contradiction", {}
    for p in payments:
        if p["term"] is not None:
            if p["term"] not in paid:
                return "held", "invalid_allocation", {}
            paid[p["term"]] += p["amount"]
    capacity = {t["term"]: t["amount"] - paid[t["term"]] for t in terms}
    if min(capacity.values()) < 0:
        return "held", "invalid_allocation", {}
    # The least due on a term puts as much debt as possible on all other terms.
    debt = snapshot["ledger_due"]
    room = sum(capacity.values())
    due = {}
    for name, limit in capacity.items():
        lower, upper = max(0, debt - (room - limit)), min(debt, limit)
        if lower != upper:
            return "held", "ambiguous", {}
        due[name] = lower
    if any(t["due"] != due[t["term"]] for t in terms):
        return "repair", "unique", due
    return "confirmed", "matches", due
