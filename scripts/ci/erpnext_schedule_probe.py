"""Observe ERPNext's journal cancellation through the Payment Entry selector."""

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path

import frappe
from erpnext.accounts import utils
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


def ledger(doc):
    return frappe.get_all(
        "Payment Ledger Entry",
        filters={"against_voucher_type": doc.doctype, "against_voucher_no": doc.name, "delinked": 0},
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
    reconcile_invoice_with_journal = fixtures.TestPaymentReconciliation.reconcile_invoice_with_journal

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
        (OUT / "native.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        self.assertEqual(history["cancelled"]["outstanding"], 9000)
        self.assertEqual(payment.docstatus, 1)
        self.assertEqual(journal.docstatus, 2)
        self.assertEqual(surviving, [["Tax Receivable", 1000]])
