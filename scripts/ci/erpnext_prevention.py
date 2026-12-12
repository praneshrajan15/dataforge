"""Run identical financial document operations on three separate ERPNext snapshots.

Report each observable even when it defeats the need for a repair. Use no DataForge code.
"""

import json
import os
from decimal import Decimal
from pathlib import Path

import frappe
from erpnext.accounts.doctype.payment_entry import payment_entry
from erpnext.accounts.doctype.payment_reconciliation import test_payment_reconciliation as fixtures

OUT = Path(os.environ["SCHEDULE_OBSERVATIONS"])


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


def record(name, fields):
    result = {
        "erpnext": os.environ["ERP_REVISION"],
        "frappe": os.environ["FRAPPE_REVISION"],
        "payments": os.environ["PAYMENTS_REVISION"],
        "run": os.environ["GITHUB_RUN_ID"],
        **fields,
    }
    (OUT / f"{name}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


class Prevention(fixtures.ERPNextTestSuite):
    setUp = fixtures.TestPaymentReconciliation.setUp
    create_sales_invoice = fixtures.TestPaymentReconciliation.create_sales_invoice
    create_journal_entry = fixtures.TestPaymentReconciliation.create_journal_entry
    create_payment_reconciliation = fixtures.TestPaymentReconciliation.create_payment_reconciliation

    def test_cancellation(self):
        from erpnext.accounts.doctype.payment_entry.test_payment_entry import (
            create_payment_terms_template,
        )

        self.assertEqual(frappe.local.site, "test_site")
        self.assertTrue(frappe.conf.mute_emails)
        create_payment_terms_template()
        doc = self.create_sales_invoice(do_not_submit=True)
        doc.payment_terms_template = "Test Receivable Template"
        doc.set("payment_schedule", [])
        doc.save().submit()
        self.assertEqual([paise(t.payment_amount) for t in doc.payment_schedule], [8475, 1525])
        journal = self.create_journal_entry(self.bank, self.debit_to, 90)
        journal.accounts[1].party_type = "Customer"
        journal.accounts[1].party = self.customer
        journal.save().submit()
        reconciliation = self.create_payment_reconciliation()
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
        doc.reload()
        self.assertEqual([paise(t.outstanding) for t in doc.payment_schedule], [0, 1000])
        payment = payment_entry.get_payment_entry(doc.doctype, doc.name)
        payment.save().submit()
        journal.reload().cancel()
        doc.reload()
        payment.reload()
        ref = [
            [r.payment_term, paise(r.allocated_amount)]
            for r in payment.references
            if r.reference_doctype == doc.doctype and r.reference_name == doc.name
        ]
        stored = [[t.payment_term, paise(t.outstanding)] for t in doc.payment_schedule]
        shown = selector(doc)
        expected = [["Basic Amount Receivable", 8475], ["Tax Receivable", 525]]
        self.assertEqual(ref, [["Tax Receivable", 1000]])
        self.assertEqual((payment.docstatus, journal.reload().docstatus), (1, 2))
        self.assertEqual(paise(doc.outstanding_amount), 9000)
        record(
            "cancellation",
            {
                "payment": ref,
                "stored": stored,
                "selector": shown,
                "invoice_due": 9000,
                "preserved": stored == shown == expected,
            },
        )

    def test_payment_request(self):
        """Read the amount of an unsent, unsubmitted request in a different case."""
        from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_term
        from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

        self.assertEqual(frappe.local.site, "test_site")
        self.assertTrue(frappe.conf.mute_emails)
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
            schedules=frappe.as_json([doc.payment_schedule[0].as_dict()]),
        )
        self.assertEqual(request.docstatus, 0)
        amount = paise(request.grand_total)
        result = {
            "first_due": 10000,
            "unsent_request": amount,
            "amount_matches": amount == 10000,
            "submitted": False,
        }
        record("request", result)
