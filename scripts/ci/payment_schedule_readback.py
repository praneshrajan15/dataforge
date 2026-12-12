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


def readback(folder):
    def read(name):
        return json.loads((folder / f"{name}.json").read_bytes())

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
    for label, kind in (("sales", "Sales Invoice"), ("purchase", "Purchase Invoice")):
        report = read(label)
        original = report["before"]
        if label == "sales":
            require(original == captured["history"]["cancelled"], "different source history")
        evidence = report["snapshot"]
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
    require(request["first_due"] == 10000 and request["submitted"] is False, "unsubmitted control")
    release = request["unsent_request"] == request["first_due"]
    require(request["release"] is release, "false release claim")
    return {
        "selector_verified": True,
        "recovery_verified": True,
        "request_matches": release,
        "release": release,
        "run": read("revisions")["run"],
    }


if __name__ == "__main__":
    print(json.dumps(readback(Path(sys.argv[1])), indent=2))
