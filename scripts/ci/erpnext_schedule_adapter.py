"""A deliberately fixture-only bridge between Frappe 3.14 and the Python 3.12 CLI.

The two procedures share only evidence capture, the guarded database transaction
and readback. The ordinary arm computes its own answer without a model or Z3.
"""

import hashlib
import json
import os
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path

import frappe
from erpnext.tests.payment_schedule_native import native


class ScheduleConflictError(Exception):
    """An observation has changed since approval."""


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def paise(value):
    amount = Decimal(str(value)) * 100
    if amount != int(amount):
        raise ValueError("Unexpected fractional paise")
    return int(amount)


def disposable():
    if not (
        os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
        and frappe.local.site == "test_site"
        and frappe.conf.mute_emails
        and os.environ.get("SCHEDULE_OBSERVATIONS")
    ):
        raise RuntimeError("Disposable hosted ERPNext test only")


def setup_journal():
    disposable()
    frappe.db.sql_ddl(
        """CREATE TABLE df_schedule_test (
        seq BIGINT AUTO_INCREMENT PRIMARY KEY, payload LONGTEXT NOT NULL,
        previous CHAR(64) NOT NULL, digest CHAR(64) NOT NULL
        ) ENGINE=InnoDB"""
    )


def snapshot(doc, payment, journal):
    """Capture both current balances and independently posted, active evidence."""
    disposable()
    doc.reload()
    payment.reload()
    journal.reload()
    if (
        doc.company != "_Test Company"
        or doc.currency != "INR"
        or doc.company_currency != "INR"
        or doc.conversion_rate != 1
        or doc.is_return
        or doc.docstatus != 1
        or journal.docstatus != 2
        or journal.company != doc.company
        or payment.docstatus != 1
        or payment.company != doc.company
        or len(payment.references) != 1
        or len(doc.payment_schedule) != 2
    ):
        raise ScheduleConflictError("Unsupported or changed fixture")
    ref = payment.references[0]
    if (ref.reference_doctype, ref.reference_name) != (doc.doctype, doc.name):
        raise ScheduleConflictError("Reference moved")
    entries = frappe.db.sql(
        """SELECT voucher_type, voucher_no, amount_in_account_currency, account_currency
           FROM `tabPayment Ledger Entry`
           WHERE against_voucher_type=%s AND against_voucher_no=%s AND delinked=0
           ORDER BY voucher_type, voucher_no""",
        (doc.doctype, doc.name),
    )
    expected = sorted(
        [
            (doc.doctype, doc.name, 10000, "INR"),
            ("Payment Entry", payment.name, -1000, "INR"),
        ]
    )
    if [(dt, key, paise(amount), cur) for dt, key, amount, cur in entries] != expected:
        raise ScheduleConflictError("Unexpected ledger membership or amount")
    if (
        paise(ref.allocated_amount) != 1000
        or paise(doc.grand_total) != 10000
        or paise(doc.outstanding_amount) != 9000
        or [r.payment_term for r in doc.payment_schedule]
        != ["Basic Amount Receivable", "Tax Receivable"]
        or [paise(r.payment_amount) for r in doc.payment_schedule] != [8475, 1525]
        or ref.payment_term not in {r.payment_term for r in doc.payment_schedule}
    ):
        raise ScheduleConflictError("Source no longer matches this two-term experiment")
    terms = []
    for row in doc.payment_schedule:
        if (
            row.discounted_amount
            or paise(row.base_outstanding) != paise(row.outstanding)
            or paise(row.base_paid_amount) != paise(row.paid_amount)
        ):
            raise ScheduleConflictError("Discount or base currency mismatch")
        terms.append(
            {
                "term": row.payment_term,
                "amount": paise(row.payment_amount),
                "paid": paise(row.paid_amount),
                "due": paise(row.outstanding),
            }
        )
    return {
        "version": "payment_schedule_v1",
        "company": doc.company,
        "currency": doc.currency,
        "doctype": doc.doctype,
        "invoice": doc.name,
        "gross": paise(doc.grand_total),
        "ledger_due": sum(paise(row[2]) for row in entries),
        "invoice_due": paise(doc.outstanding_amount),
        "terms": terms,
        "complete": True,
        "payments": [
            {"reference": ref.name, "term": ref.payment_term, "amount": paise(ref.allocated_amount)}
        ],
    }


def decide(arm, evidence):
    if arm == "native":
        status, _, due = native(evidence)
        return status, due
    if arm != "dataforge":
        raise ValueError("Unregistered procedure")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "snapshot.json"
        path.write_text(canonical(evidence), encoding="utf-8")
        result = subprocess.run(
            [os.environ["SCHEDULE_CLI"], "inspect-payment-schedule", str(path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=40,
            cwd=folder,
        )
    if result.returncode not in (0, 1) or not result.stdout:
        raise RuntimeError(result.stderr[-1200:])
    answer = json.loads(result.stdout)
    if answer["snapshot_sha256"] != digest(evidence) or result.returncode != 0:
        raise ScheduleConflictError("CLI refused this snapshot")
    return answer["status"], answer["due"]


def locked_state(doc, payment, journal):
    # A direct child update in ERPNext may leave the invoice timestamp unchanged.
    # Lock the evidence itself. Only the current fixture's two document types are allowed.
    disposable()
    if doc.doctype not in ("Sales Invoice", "Purchase Invoice"):
        raise ScheduleConflictError("Unexpected document")
    for table, key in (
        (doc.doctype, doc.name),
        ("Payment Entry", payment.name),
        ("Journal Entry", journal.name),
    ):
        frappe.db.sql(f"SELECT name FROM `tab{table}` WHERE name=%s FOR UPDATE", (key,))
    for table, key in (("Payment Schedule", doc.name), ("Payment Entry Reference", payment.name)):
        frappe.db.sql(f"SELECT name FROM `tab{table}` WHERE parent=%s FOR UPDATE", (key,))
    frappe.db.sql(
        """SELECT name FROM `tabPayment Ledger Entry`
           WHERE against_voucher_type=%s AND against_voucher_no=%s FOR UPDATE""",
        (doc.doctype, doc.name),
    )
    return snapshot(doc, payment, journal)


def audit():
    previous = "0" * 64
    events = []
    for raw, parent, checksum in frappe.db.sql(
        "SELECT payload, previous, digest FROM df_schedule_test ORDER BY seq FOR UPDATE"
    ):
        if parent != previous or digest([parent, raw]) != checksum:
            raise ScheduleConflictError("Journal mismatch")
        events.append(json.loads(raw))
        previous = checksum
    return events, previous


def transact(doc, payment, journal, arm, approved, action, *, interrupt=False):
    """One operation per fixture and arm. Keep the before image in the same SQL transaction."""
    disposable()
    frappe.db.rollback()  # start with a fresh view after any other writer
    try:
        current = locked_state(doc, payment, journal)
        events, parent = audit()
        prior = [
            e
            for e in events
            if e["arm"] == arm and e["invoice"] == doc.name and e["doctype"] == doc.doctype
        ]
        if action == "rollback":
            if len(prior) != 1 or current != prior[0]["after"] or approved != prior[0]["before"]:
                raise ScheduleConflictError("Recovery cannot overwrite a later edit")
            target = approved
        elif action == "apply":
            if prior:
                if (
                    len(prior) == 1
                    and current == prior[0]["after"]
                    and approved == prior[0]["before"]
                ):
                    frappe.db.rollback()
                    return 0
                raise ScheduleConflictError("Approval consumed")
            if current != approved:
                raise ScheduleConflictError("Stale approval")
            status, due = decide(arm, current)
            if status != "repair" or set(due) != {t["term"] for t in current["terms"]}:
                raise ScheduleConflictError("Missing or invalid repair")
            target = json.loads(canonical(current))
            for term in target["terms"]:
                # Check the submitted reference again at the last possible boundary.
                # Even a faulty evaluator returning a balanced vector must not write it.
                projected = due[term["term"]]
                payment_ref = current["payments"][0]
                credit = payment_ref["amount"] if payment_ref["term"] == term["term"] else 0
                if (
                    type(projected) is not int
                    or projected < 0
                    or projected + credit != term["amount"]
                ):
                    raise ScheduleConflictError("Proposal contradicts the submitted payment")
                term["due"] = projected
                term["paid"] = credit
        else:
            raise ValueError("Unknown operation")
        event = {
            "arm": arm,
            "invoice": doc.name,
            "doctype": doc.doctype,
            "action": action,
            "before": current,
            "after": target,
        }
        raw = canonical(event)
        frappe.db.sql(
            "INSERT INTO df_schedule_test (payload, previous, digest) VALUES (%s,%s,%s)",
            (raw, parent, digest([parent, raw])),
        )
        edits = 0
        for row, term in zip(doc.payment_schedule, target["terms"], strict=True):
            if row.payment_term != term["term"]:
                raise ScheduleConflictError("Changed term")
            if paise(row.outstanding) != term["due"]:
                frappe.db.set_value(
                    "Payment Schedule",
                    row.name,
                    {
                        "paid_amount": Decimal(term["paid"]) / 100,
                        "base_paid_amount": Decimal(term["paid"]) / 100,
                        "outstanding": Decimal(term["due"]) / 100,
                        "base_outstanding": Decimal(term["due"]) / 100,
                    },
                    update_modified=False,
                )
                edits += 1
                if interrupt:
                    raise InterruptedError("Rollback the first updated row and journal entry")
        if snapshot(doc, payment, journal) != target:
            raise ScheduleConflictError("Storage readback failed")
        frappe.db.commit()
        return edits
    except Exception:
        frappe.db.rollback()
        raise
