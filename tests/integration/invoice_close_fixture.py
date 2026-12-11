"""Build a synthetic close from separate issuance and amount-export paths."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from test_invoice_report import ISSUER, ReportFiles, invoice_csv, report_files

InvoiceKey = tuple[str, str, str]
_PERIOD_START = date(2026, 11, 1)
_PERIOD_END = date(2026, 12, 1)
_CUTOFF = "2026-12-01T03:00:00+05:30"
_REPORT_ID = "synthetic-november-close"
_ISSUED_COUNT = 96
_THRESHOLD_CENTS = 100_000


@dataclass(frozen=True)
class _IssuanceEvent:
    key: InvoiceKey
    effective_at: str
    action: Literal["issued", "revised", "voided"] = "issued"
    issuer: str = ISSUER


@dataclass(frozen=True)
class BillingClose:
    """Expose the issued population, source witness and expected recipient outcome."""

    files: ReportFiles
    before: bytes
    corrected: bytes
    expected_queue: tuple[InvoiceKey, ...]
    expected_members: tuple[InvoiceKey, ...]
    changed_key: InvoiceKey
    excluded_keys: tuple[InvoiceKey, ...]
    earlier_key: InvoiceKey
    report_id: str


def _key(number: int, revision: str = "R1") -> InvoiceKey:
    return f"B{number:04}", "USD", revision


def _events() -> tuple[_IssuanceEvent, ...]:
    events = [
        _IssuanceEvent(_key(number), f"2026-11-{(number - 1) % 30 + 1:02}T12:00:00+05:30")
        for number in range(1, _ISSUED_COUNT + 1)
    ]
    events.extend(
        (
            _IssuanceEvent(_key(97), "2026-11-14T10:00:00+05:30"),
            _IssuanceEvent(_key(97), "2026-12-01T02:59:00+05:30", "voided"),
            _IssuanceEvent(_key(98), "2026-10-31T23:59:59+05:30"),
            _IssuanceEvent(_key(99), "2026-12-01T00:00:00+05:30"),
            _IssuanceEvent(_key(100), "2026-11-25T16:00:00+05:30", issuer="other-seller"),
            _IssuanceEvent(_key(17, "R2"), "2026-11-30T21:29:59Z", "revised"),
            _IssuanceEvent(_key(17, "R3"), _CUTOFF, "revised"),
        )
    )
    return tuple(events)


def _closed_members(events: tuple[_IssuanceEvent, ...]) -> tuple[InvoiceKey, ...]:
    cutoff = datetime.fromisoformat(_CUTOFF)
    issued: dict[tuple[str, str], tuple[date, InvoiceKey]] = {}
    for event in sorted(events, key=lambda event: datetime.fromisoformat(event.effective_at)):
        effective = datetime.fromisoformat(event.effective_at)
        if event.issuer != ISSUER or effective >= cutoff:
            continue
        identity = event.key[:2]
        if event.action == "issued":
            issued[identity] = (effective.astimezone(cutoff.tzinfo).date(), event.key)
        elif event.action == "voided":
            issued.pop(identity)
        else:
            issue_date, _ = issued[identity]
            issued[identity] = (issue_date, event.key)
    return tuple(
        sorted(key for issue, key in issued.values() if _PERIOD_START <= issue < _PERIOD_END)
    )


def _amount(cents: int) -> str:
    dollars, remainder = divmod(cents, 100)
    return f"{dollars:,}.{remainder:02}" if remainder else f"{dollars:,}"


def build_close(directory: Path) -> BillingClose:
    """Write one private fixture and validate its register against fixed close expectations."""
    events = _events()
    members = _closed_members(events)
    earlier, changed, later = (_key(17, revision) for revision in ("R1", "R2", "R3"))
    excluded = (_key(97), _key(98), _key(99), _key(100), earlier, later)
    expected = tuple(
        changed if number == 17 else _key(number) for number in range(1, _ISSUED_COUNT + 1)
    )
    assert members == expected
    assert set(members).isdisjoint(excluded)

    # The issuer's amount export is a separate projection. It includes older and newer revisions,
    # and other invoices from the same issuer, regardless of the register's cutoff and population.
    ledger_cents = {_key(number): 127 + (number * 7_919) % 270_000 for number in range(1, 100)}
    ledger_cents.update(
        {
            changed: 10_200,
            later: 10_350,
            _key(18): 102_000,
            _key(19): 99_999,
            _key(20): 100_000,
            _key(21): 100_001,
        }
    )
    source = invoice_csv(
        tuple((key, _amount(value)) for key, value in reversed(ledger_cents.items()))
    )
    corrected = invoice_csv(tuple((key, _amount(ledger_cents[key])) for key in members))
    before = invoice_csv(
        tuple((key, "1,020" if key == changed else _amount(ledger_cents[key])) for key in members)
    )
    directory.mkdir(parents=True, exist_ok=True)
    files = report_files(directory, expected=members, staged_bytes=before, source_bytes=source)
    files.write_register(
        report_id=_REPORT_ID,
        period_start=str(_PERIOD_START),
        period_end=str(_PERIOD_END),
        cutoff=_CUTOFF,
        producer="synthetic-issuance-event-log",
    )
    files.write_contract(
        report_id=_REPORT_ID,
        period_start=str(_PERIOD_START),
        period_end=str(_PERIOD_END),
        cutoff=_CUTOFF,
    )
    (files.state / "issuance-events.json").write_text(
        json.dumps([asdict(event) for event in events], indent=2) + "\n", encoding="utf-8"
    )

    expected_queue = tuple(key for key in members if ledger_cents[key] >= _THRESHOLD_CENTS)
    assert {changed, _key(19)}.isdisjoint(expected_queue)
    assert {_key(18), _key(20), _key(21)} <= set(expected_queue)
    return BillingClose(
        files, before, corrected, expected_queue, members, changed, excluded, earlier, _REPORT_ID
    )
