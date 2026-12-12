"""Verify the public, disposable-site demonstration without importing Frappe or DataForge.

A passing regression can reproduce a downstream error. Release remains blocked
unless both the schedule selector and the unsent payment request are right.
"""

import hashlib
import json
import sys
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def require(condition, label):
    if not condition:
        raise ValueError(label)


def bind(name, payload, revisions):
    """Correlate observations at capture time. This digest is not a signature."""
    fields = ("candidate", "run", "attempt", "instance", "erpnext", "frappe", "payments")
    scope = {k: revisions.get(k) for k in fields}
    require(all(isinstance(v, str) and v for v in scope.values()), "incomplete binding")
    body = canonical([scope, name, payload]).encode()
    return dict(payload, binding=hashlib.sha256(body).hexdigest())


def readback(folder):
    rev = json.loads((folder / "revisions.json").read_bytes())
    bound = "instance" in rev or "attempt" in rev

    def read(name):
        data = json.loads((folder / f"{name}.json").read_bytes())
        if bound:
            require(
                data == bind(name, {k: v for k, v in data.items() if k != "binding"}, rev),
                "missing or inconsistent binding",
            )
        else:
            require("binding" not in data, "mixed capture versions")
        return data

    def digest(value):
        return hashlib.sha256(canonical(value).encode()).hexdigest()

    captured = read("native")
    require(captured["payment"] == [["Tax Receivable", 1000]], "payment term")
    require((captured["payment_status"], captured["cancelled_status"]) == (1, 2), "statuses")
    reverse = read("reverse")
    require(reverse["original"] == reverse["both_cancelled"], "payment cancelled first")
    require(
        reverse["payment_cancelled"]["selector"] == [["Tax Receivable", 1000]], "reverse selector"
    )
    require(
        reverse["both_cancelled"]["selector"]
        == [["Basic Amount Receivable", 8475], ["Tax Receivable", 1525]],
        "reverse final",
    )
    previous = "0" * 64
    target_matches = False
    target_blocked = None
    for label, kind in (("sales", "Sales Invoice"), ("purchase", "Purchase Invoice")):
        report = read(label)
        original = report["before"]
        if label == "sales":
            require(original == captured["history"]["cancelled"], "different source history")
        evidence = report["snapshot"]
        if label == "sales":
            subject = evidence["invoice"]
            if bound:
                require("draft" in report, "missing target observation")
                draft = report["draft"]
                require(
                    draft["observed"] == report["arms"]["dataforge"]["applied"]
                    and draft["invoice"] == subject
                    and draft["term"] == "Tax Receivable"
                    and draft["submitted"] is False,
                    "wrong subject or state",
                )
                target_blocked = draft.get("blocked")
                if "blocked" in draft:
                    require(
                        target_blocked == "existing_payment_entry" and draft["amount"] is None,
                        "inconsistent refusal",
                    )
                else:
                    target_matches = draft["amount"] == 525
        require(evidence["doctype"] == kind and evidence["complete"] is True, "scope")
        require(evidence["currency"] == "INR" and evidence["gross"] == 10000, "gross")
        require(
            [row[1] for row in original["ledger"] if row[0] == kind] == [evidence["invoice"]],
            "invoice identity",
        )
        require(len(evidence["payments"]) == 1, "payment count")
        ref = evidence["payments"][0]
        require((ref["term"], ref["amount"]) == ("Tax Receivable", 1000), "attribution")
        require(
            original["outstanding"] == evidence["invoice_due"] == evidence["ledger_due"] == 9000,
            "debt",
        )
        require(
            sorted((row[0], row[2], row[3]) for row in original["ledger"])
            == sorted([(kind, 10000, "INR"), ("Payment Entry", -1000, "INR")]),
            "ledger",
        )
        terms = [["Basic Amount Receivable", 8475, 0, 8475], ["Tax Receivable", 1525, 1000, 525]]
        expected = [[key, due] for key, _, _, due in terms]
        require(
            original["selector"] == [["Basic Amount Receivable", 7475], ["Tax Receivable", 1525]],
            "no discrepancy",
        )
        require(
            original["terms"]
            == [[t["term"], t["amount"], t["paid"], t["due"]] for t in evidence["terms"]],
            "snapshot",
        )
        require(
            original["terms"]
            == [["Basic Amount Receivable", 8475, 1000, 7475], ["Tax Receivable", 1525, 0, 1525]],
            "stored values",
        )
        for arm in ("native", "dataforge"):
            trace = report["arms"][arm]
            require(
                trace["applied"] == dict(original, terms=terms, selector=expected),
                "operator readback",
            )
            require(trace["restored"] == original, "incomplete rollback")
            conflict = dict(
                original,
                terms=[["Basic Amount Receivable", 8475, 1, 8474], terms[1]],
                selector=[["Basic Amount Receivable", 8474], expected[1]],
            )
            require(trace["recovery_conflict_held"] == conflict, "lost concurrent edit")
            require(trace["retry_writes"] == 0, "repeat write")
            for check in (
                "interrupted_write_reverted",
                "interrupted_recovery_reverted",
                "stale_approval_held",
                "wrong_balanced_proposal_held",
            ):
                require(trace[check] is True, check)
            require(
                trace["journal_parent"] == previous and len(trace["events"]) == 2, "journal gap"
            )
            after = dict(
                evidence,
                terms=[{"term": k, "amount": a, "paid": p, "due": d} for k, a, p, d in terms],
            )
            for i, (action, src, dst) in enumerate(
                (("apply", evidence, after), ("rollback", after, evidence))
            ):
                event = {
                    "arm": arm,
                    "doctype": kind,
                    "invoice": evidence["invoice"],
                    "action": action,
                    "before": src,
                    "after": dst,
                }
                require(trace["events"][i] == event, "journal event")
                previous = digest([previous, canonical(event)])
            require(previous == trace["journal_head"], "journal head")
        require(
            report["arms"]["native"]["protected_sha256"]
            == report["arms"]["dataforge"]["protected_sha256"],
            "different protected state",
        )

    request = read("request")
    fields = {"first_due", "submitted", "unsent_request", "release"}
    if bound:
        fields.update(("invoice", "binding"))
        require(bool(request.get("invoice")) and request["invoice"] != subject, "control subject")
    require(set(request) == fields, "mixed request source")
    require(request["first_due"] == 10000 and request["submitted"] is False, "unsubmitted control")
    release = request["unsent_request"] == request["first_due"]
    require(request["release"] is release, "false release claim")
    return {
        "selector_verified": True,
        "recovery_verified": True,
        "request_matches": release,
        "release": release and target_matches,
        "run": rev["run"],
        **(
            {"target_request_matches": target_matches, "target_blocked": target_blocked}
            if bound
            else {}
        ),
    }


if __name__ == "__main__":
    print(json.dumps(readback(Path(sys.argv[1])), indent=2))
