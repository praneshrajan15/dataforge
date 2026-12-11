"""Observe native statements in a disposable ERPNext installation on the hosted runner."""

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path

from erpnext.accounts.doctype.process_statement_of_accounts import (
    process_statement_of_accounts as statements,
)
from erpnext.accounts.doctype.process_statement_of_accounts import (
    test_process_statement_of_accounts as fixtures,
)
from freezegun import freeze_time


class StatementProbe(fixtures.ERPNextTestSuite, fixtures.AccountsTestMixin):
    """Use native invoice submission, statement persistence and report generation."""

    def _submit(self, day: str, value: int) -> None:
        sale = fixtures.create_sales_invoice(
            customer=self.customer, rate=value, posting_date=day, do_not_save=True
        )
        sale.due_date = day
        sale.insert().submit()
        sale.reload()
        self.assertEqual(sale.outstanding_amount, value)

    def _statements(self, case: str) -> dict[str, list[int]]:
        reports = {}
        for name in ("General Ledger", "Accounts Receivable"):
            statement = fixtures.create_process_soa(
                name=f"_Test DataForge {case} {name}",
                customers=[{"customer": self.customer}],
                report=name,
                from_date="2026-04-01",
                posting_date="2026-06-01",
                to_date="2026-10-02",
            )
            statement.reload()
            self.assertFalse(statement.enable_auto_email)
            report = statements.get_statement_dict(statement, get_statement_dict=True)
            self.assertEqual(set(report), {self.customer})
            age = report[self.customer][1][0]
            keys = ("outstanding", "range1", "range2", "range3", "range4", "range5")
            values = [Decimal(str(age[key])) for key in keys]
            self.assertTrue(all(value == int(value) for value in values))
            reports[name] = [int(value) for value in values]
        return reports

    def test_statement_dates(self) -> None:
        # Reuse the upstream setup without discovering the rest of its test class.
        fixtures.TestProcessStatementOfAccounts.setUp(self)
        with freeze_time("2026-12-02"):
            self.create_customer(customer_name="_Test DataForge Statements")
            self._submit("2026-05-10", 1000)
            self._submit("2026-09-25", 5000)
            reports = self._statements("original")
            self._submit("2026-10-02", 200)
            self._submit("2026-10-03", 300)
            boundary = self._statements("boundary")
            module_bytes = Path(statements.__file__).read_bytes()
            with Path(os.environ["STATEMENT_OBSERVATION"]).open("x", encoding="utf-8") as out:
                json.dump(
                    {
                        "module_sha256": hashlib.sha256(module_bytes).hexdigest(),
                        "reports": reports,
                        "boundary": boundary,
                    },
                    out,
                )
