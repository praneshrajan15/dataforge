"""Observe ERPNext's journal cancellation through the Payment Entry selector."""

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import frappe
from erpnext.accounts import utils
from erpnext.accounts.doctype.payment_entry import payment_entry
from erpnext.accounts.doctype.payment_reconciliation import test_payment_reconciliation as fixtures
from erpnext.tests import erpnext_schedule_adapter as adapter
from erpnext.tests.payment_schedule_readback import bind

OUT = Path(os.environ["SCHEDULE_OBSERVATIONS"])
REVISIONS = json.loads((OUT / "revisions.json").read_bytes())


def capture(name, payload):
    (OUT / f"{name}.json").write_text(
        json.dumps(bind(name, payload, REVISIONS), indent=2), encoding="utf-8"
    )


def paise(value):
    amount = Decimal(str(value)) * 100
    if amount != int(amount):
        raise ValueError("Unexpected fractional paise")
    return int(amount)


def selector(doc):
    sales = doc.doctype == "Sales Invoice"
    rows = payment_entry.get_outstanding_reference_documents(
        {
            "company": doc.company,
            "party_type": "Customer" if sales else "Supplier",
            "party": doc.customer if sales else doc.supplier,
            "party_account": doc.debit_to if sales else doc.credit_to,
            "payment_type": "Receive" if sales else "Pay",
            "get_outstanding_invoices": True,
        }
    )
    return sorted(
        [row["payment_term"], paise(row["outstanding_amount"])]
        for row in rows
        if row["voucher_type"] == doc.doctype and row["voucher_no"] == doc.name
    )


def ledger(doc):
    return frappe.get_all(
        "Payment Ledger Entry",
        filters={
            "against_voucher_type": doc.doctype,
            "against_voucher_no": doc.name,
            "delinked": 0,
        },
        fields=["voucher_type", "voucher_no", "amount_in_account_currency", "account_currency"],
        order_by="voucher_type, voucher_no, name",
    )


def observe(doc):
    doc.reload()
    return {
        "outstanding": paise(doc.outstanding_amount),
        "terms": [
            [t.payment_term, paise(t.payment_amount), paise(t.paid_amount), paise(t.outstanding)]
            for t in doc.payment_schedule
        ],
        "ledger": [
            [r.voucher_type, r.voucher_no, paise(r.amount_in_account_currency), r.account_currency]
            for r in ledger(doc)
        ],
        "selector": selector(doc),
    }


class ScheduleProbe(fixtures.ERPNextTestSuite):
    """Exercise only the synthetic case. Reuse the upstream helper methods."""

    setUp = fixtures.TestPaymentReconciliation.setUp
    create_sales_invoice = fixtures.TestPaymentReconciliation.create_sales_invoice
    make_invoice_with_terms = fixtures.TestPaymentReconciliation.make_invoice_with_terms
    create_journal_entry = fixtures.TestPaymentReconciliation.create_journal_entry
    create_payment_reconciliation = fixtures.TestPaymentReconciliation.create_payment_reconciliation
    reconcile_invoice_with_journal = (
        fixtures.TestPaymentReconciliation.reconcile_invoice_with_journal
    )

    def test_surviving_allocation(self):
        self.assertEqual(frappe.local.site, "test_site")
        self.assertTrue(frappe.conf.mute_emails)
        doc = self.make_invoice_with_terms()
        history = {"issued": observe(doc)}
        journal = self.create_journal_entry(self.bank, self.debit_to, 90)
        journal.accounts[1].party_type = "Customer"
        journal.accounts[1].party = self.customer
        journal.save().submit()
        self.reconcile_invoice_with_journal(doc)
        history["reconciled"] = observe(doc)
        payment = payment_entry.get_payment_entry(doc.doctype, doc.name)
        payment.save().submit()
        history["paid"] = observe(doc)
        journal.reload().cancel()
        history["cancelled"] = observe(doc)
        payment.reload()
        surviving = [
            [r.payment_term, paise(r.allocated_amount)]
            for r in payment.references
            if (r.reference_doctype, r.reference_name) == (doc.doctype, doc.name)
        ]
        result = {
            "history": history,
            "payment": surviving,
            "payment_status": payment.docstatus,
            "cancelled_status": journal.reload().docstatus,
            "module_hashes": {
                m.__name__: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()
                for m in (utils, payment_entry, fixtures)
            },
        }
        capture("native", result)
        self.assertEqual(history["cancelled"]["outstanding"], 9000)
        self.assertEqual(payment.docstatus, 1)
        self.assertEqual(journal.docstatus, 2)
        self.assertEqual(surviving, [["Tax Receivable", 1000]])
        self.assertEqual(
            history["cancelled"]["selector"],
            [["Basic Amount Receivable", 7475], ["Tax Receivable", 1525]],
        )
        adapter.setup_journal()
        with self.subTest(case="sales"):
            self.exercise("sales", doc, payment, journal)
        with self.subTest(case="purchase"):
            self.purchase()
        with self.subTest(case="request"):
            self.payment_request_control()
        with self.subTest(case="payment_cancelled_first"):
            self.payment_cancelled_first()

    def payment_cancelled_first(self):
        doc = self.make_invoice_with_terms()
        original = observe(doc)
        journal = self.create_journal_entry(self.bank, self.debit_to, 90)
        journal.accounts[1].party_type = "Customer"
        journal.accounts[1].party = self.customer
        journal.save().submit()
        self.reconcile_invoice_with_journal(doc)
        payment = payment_entry.get_payment_entry(doc.doctype, doc.name)
        payment.save().submit()
        payment.reload().cancel()
        intermediate = observe(doc)
        journal.reload().cancel()
        after = observe(doc)
        capture(
            "reverse",
            {"original": original, "payment_cancelled": intermediate, "both_cancelled": after},
        )
        self.assertEqual(intermediate["outstanding"], 1000)
        self.assertEqual(after, original)

    create_purchase_invoice = fixtures.TestPaymentReconciliation.create_purchase_invoice

    def purchase(self):
        self.supplier = "_Test Supplier"
        doc = self.create_purchase_invoice(do_not_submit=True)
        doc.payment_terms_template = "Test Receivable Template"
        doc.set("payment_schedule", [])
        doc.save().submit()
        journal = self.create_journal_entry(self.creditors, self.bank, 90)
        journal.accounts[0].party_type = "Supplier"
        journal.accounts[0].party = self.supplier
        journal.save().submit()
        reconciliation = self.create_payment_reconciliation(party_is_customer=False)
        reconciliation.get_unreconciled_entries()
        reconciliation.allocate_entries(
            frappe._dict(
                {
                    "invoices": [
                        i.as_dict() for i in reconciliation.invoices if i.invoice_number == doc.name
                    ],
                    "payments": [
                        p.as_dict()
                        for p in reconciliation.payments
                        if p.reference_name == journal.name
                    ],
                }
            )
        )
        reconciliation.reconcile()
        payment = payment_entry.get_payment_entry(doc.doctype, doc.name)
        payment.reference_no = "TEST-SCHEDULE"
        payment.save().submit()
        journal.reload().cancel()
        self.exercise("purchase", doc, payment, journal)

    def exercise(self, label, doc, payment, journal):
        def protected():
            # Check submitted documents and adjacent schedules independently of the CLI.
            rows = frappe.db.sql(
                "SELECT * FROM `tabPayment Schedule` WHERE parent=%s AND parenttype=%s ORDER BY name",
                (doc.name, doc.doctype),
                as_dict=True,
            )
            for row in rows:
                for key in ("paid_amount", "base_paid_amount", "outstanding", "base_outstanding"):
                    row.pop(key)
            return adapter.digest(
                [
                    rows,
                    frappe.db.sql("SELECT * FROM `tabJournal Entry` ORDER BY name"),
                    frappe.db.sql("SELECT * FROM `tabJournal Entry Account` ORDER BY name"),
                    frappe.db.sql("SELECT * FROM `tabGL Entry` ORDER BY name"),
                    frappe.db.sql("SELECT * FROM `tabPayment Ledger Entry` ORDER BY name"),
                    frappe.db.sql("SELECT * FROM `tabPayment Entry Reference` ORDER BY name"),
                    frappe.db.sql("SELECT * FROM `tabPayment Entry` ORDER BY name"),
                    frappe.db.sql(
                        "SELECT * FROM `tabPayment Schedule` WHERE parent != %s OR parenttype != %s ORDER BY name",
                        (doc.name, doc.doctype),
                    ),
                    frappe.db.sql(f"SELECT * FROM `tab{doc.doctype}` WHERE name=%s", (doc.name,)),
                ]
            )

        def reread():
            # End the earlier transaction, open a new document and ask the actual selector.
            frappe.db.rollback()
            return observe(frappe.get_doc(doc.doctype, doc.name))

        frappe.db.commit()
        before = reread()
        original = protected()
        approved = adapter.snapshot(doc, payment, journal)
        self.assertEqual(approved["payments"][0]["term"], "Tax Receivable")
        self.assertEqual(approved["payments"][0]["amount"], 1000)
        expected = [["Basic Amount Receivable", 8475], ["Tax Receivable", 525]]
        self.assertNotEqual(before["selector"], expected)
        results = {"before": before, "snapshot": approved, "arms": {}}
        for arm in ("native", "dataforge"):

            def write(action, *, interrupt=False, procedure=arm):
                return adapter.transact(
                    doc, payment, journal, procedure, approved, action, interrupt=interrupt
                )

            previous = adapter.audit()
            balanced_but_wrong = {"Basic Amount Receivable": 8000, "Tax Receivable": 1000}
            with (
                patch.object(adapter, "decide", return_value=("repair", balanced_but_wrong)),
                self.assertRaisesRegex(adapter.ScheduleConflictError, "submitted payment"),
            ):
                write("apply")
            self.assertEqual(reread(), before)
            self.assertEqual(adapter.audit(), previous)
            with self.assertRaises(InterruptedError):
                write("apply", interrupt=True)
            self.assertEqual(reread(), before)
            self.assertEqual(adapter.audit(), previous)

            row = doc.payment_schedule[0]

            def alter(delta, row=row):
                frappe.db.set_value(
                    "Payment Schedule",
                    row.name,
                    {
                        "outstanding": Decimal("74.75") + delta,
                        "base_outstanding": Decimal("74.75") + delta,
                        "paid_amount": Decimal("10") - delta,
                        "base_paid_amount": Decimal("10") - delta,
                    },
                    update_modified=False,
                )
                frappe.db.commit()

            alter(Decimal("0.01"))
            with self.assertRaises(adapter.ScheduleConflictError):
                write("apply")
            self.assertEqual(reread()["terms"][0][3], 7476)
            alter(Decimal("0"))
            self.assertEqual(reread(), before)
            self.assertEqual(adapter.audit(), previous)

            start = perf_counter()
            with patch.object(frappe.local.db, "sql", wraps=frappe.db.sql) as queries:
                self.assertEqual(write("apply"), 2)
            duration = perf_counter() - start
            applied = reread()
            if arm == "dataforge" and label == "sales":
                from erpnext.accounts.doctype.payment_request.payment_request import (
                    make_payment_request,
                )

                row = next(
                    r for r in doc.reload().payment_schedule if r.payment_term == "Tax Receivable"
                )
                try:
                    draft = make_payment_request(
                        dt=doc.doctype,
                        dn=doc.name,
                        mute_email=1,
                        submit_doc=0,
                        return_doc=1,
                        schedules=json.dumps([{"name": row.name}]),
                    )
                except frappe.ValidationError as exc:
                    if str(exc) != (
                        "Payment Schedule based Payment Requests cannot be created "
                        "because a Payment Entry already exists for this document."
                    ):
                        raise
                    outcome = {"blocked": "existing_payment_entry", "amount": None}
                else:
                    self.assertEqual(draft.docstatus, 0)
                    self.assertEqual(draft.reference_name, doc.name)
                    outcome = {"amount": paise(draft.grand_total)}
                results["draft"] = {
                    "observed": reread(),
                    "invoice": doc.name,
                    "term": row.payment_term,
                    "submitted": False,
                    **outcome,
                }
            self.assertEqual(applied["selector"], expected)
            self.assertEqual([r[2:] for r in applied["terms"]], [[0, 8475], [1000, 525]])
            self.assertEqual(protected(), original)
            self.assertEqual(
                adapter.decide(arm, adapter.snapshot(doc, payment, journal))[0], "confirmed"
            )
            self.assertEqual(write("apply"), 0)
            self.assertEqual(reread(), applied)
            self.assertEqual(len(adapter.audit()[0]), len(previous[0]) + 1)
            # Inject an independent cent edit. A rollback may not erase it.
            alter(Decimal("9.99"))
            with self.assertRaises(adapter.ScheduleConflictError):
                write("rollback")
            conflict = reread()
            self.assertEqual(conflict["terms"][0][3], 8474)
            self.assertEqual(protected(), original)
            alter(Decimal("10"))  # the external writer reverses its own change
            self.assertEqual(reread(), applied)
            with self.assertRaises(InterruptedError):
                write("rollback", interrupt=True)
            self.assertEqual(reread(), applied)
            self.assertEqual(len(adapter.audit()[0]), len(previous[0]) + 1)
            self.assertEqual(write("rollback"), 2)
            restored = reread()
            self.assertEqual(restored, before)
            self.assertEqual(protected(), original)
            self.assertEqual(len(adapter.audit()[0]), len(previous[0]) + 2)
            with self.assertRaises(adapter.ScheduleConflictError):
                write("apply")
            results["arms"][arm] = {
                "applied": applied,
                "retry_writes": 0,
                "interrupted_write_reverted": True,
                "interrupted_recovery_reverted": True,
                "events": adapter.audit()[0][len(previous[0]) :],
                "journal_parent": previous[1],
                "stale_approval_held": True,
                "wrong_balanced_proposal_held": True,
                "recovery_conflict_held": conflict,
                "restored": restored,
                "apply_seconds": duration,
                "apply_sql_calls": queries.call_count,
                "protected_sha256": original,
                "journal_head": adapter.audit()[1],
                "operator_seconds": None,
            }
            capture(label, results)

    def payment_request_control(self):
        """Read the amount of an unsent, unsubmitted request in a different case."""
        from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_term
        from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

        names = ["DF first", "DF second"]
        for name in names:
            create_payment_term(name)
        template = frappe.get_doc(
            {
                "doctype": "Payment Terms Template",
                "template_name": "DF two halves",
                "allocate_payment_based_on_payment_terms": 1,
                "terms": [
                    {
                        "payment_term": name,
                        "invoice_portion": 50,
                        "credit_days": i + 1,
                        "credit_days_based_on": "Day(s) after invoice date",
                    }
                    for i, name in enumerate(names)
                ],
            }
        ).insert()
        doc = self.create_sales_invoice(qty=1, rate=1000, do_not_submit=True)
        doc.payment_terms_template = template.name
        doc.set("payment_schedule", [])
        doc.save().submit()
        receipt = self.create_journal_entry(self.bank, self.debit_to, 400)
        receipt.accounts[1].update(
            {
                "party_type": "Customer",
                "party": self.customer,
                "reference_type": doc.doctype,
                "reference_name": doc.name,
            }
        )
        receipt.save().submit()
        doc.reload()
        self.assertEqual([paise(r.outstanding) for r in doc.payment_schedule], [10000, 50000])
        request = make_payment_request(
            dt=doc.doctype,
            dn=doc.name,
            mute_email=1,
            submit_doc=0,
            return_doc=1,
            schedules=json.dumps([{"name": doc.payment_schedule[0].name}]),
        )
        self.assertEqual(request.docstatus, 0)
        amount = paise(request.grand_total)
        result = {
            "first_due": 10000,
            "unsent_request": amount,
            "release": amount == 10000,
            "submitted": False,
        }
        capture("request", dict(result, invoice=doc.name))
        self.assertEqual(amount, 50000)
        self.assertFalse(result["release"])
