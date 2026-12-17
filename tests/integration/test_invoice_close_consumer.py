"""The invoice CSV, SQLite import and operator's review queue can disagree."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from invoice_close_consumer import Consumer, Snapshot
from test_invoice_report import FULL, I01, I04, I99, SUBSET, SWAP, invoice_csv, report_files


def test_file_delivery_cannot_certify_the_sqlite_queue(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    receiver = Consumer(files.contract, tmp_path / "recipient.sqlite")
    expected = receiver.approved(FULL)
    files.recipient.write_bytes(SWAP)
    receiver.refresh()
    assert receiver.observe().queue == (I99,)
    files.recipient.write_bytes(FULL)
    assert not receiver.consumed(expected, delivered=True)
    receiver.refresh()
    assert receiver.observe().queue == (I04,)
    assert not receiver.consumed(expected, delivered=False)
    assert receiver.consumed(expected, delivered=True)
    files.recipient.write_bytes(SUBSET)
    assert not receiver.consumed(expected, delivered=True)
    receiver.refresh()
    assert receiver.observe().queue == ()
    assert not receiver.consumed(expected, delivered=True)


def test_same_queue_and_digest_cannot_hide_a_later_edit(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    database = tmp_path / "recipient.sqlite"
    receiver = Consumer(files.contract, database)
    expected = receiver.approved(FULL)
    receiver.refresh()
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE invoices SET cents = cents + 1 WHERE invoice_id = 'I01'")
    observed = receiver.observe()
    assert observed.queue == expected.queue and observed.digest == expected.digest
    assert not receiver.consumed(expected, delivered=True)
    files.recipient.write_bytes(SUBSET)
    with pytest.raises(ValueError, match="changed"):
        receiver.refresh(replacing=expected)
    assert receiver.observe() == observed


@pytest.mark.parametrize(
    "invalid",
    [
        invoice_csv(((I01, "100"), (I01, "200"))),
        invoice_csv(((I01, "1,02"),)),
        invoice_csv(((I01, "100.001"),)),
        invoice_csv(((I01, "100"),), issuer="other"),
        FULL.replace(b"invoice_id", b"amount"),
        FULL + b"wrong,width\r\n",
    ],
)
def test_failed_import_preserves_prior_state(tmp_path: Path, invalid: bytes) -> None:
    files = report_files(tmp_path)
    receiver = Consumer(files.contract, tmp_path / "recipient.sqlite")
    receiver.refresh()
    before = receiver.observe()
    files.recipient.write_bytes(invalid)
    with pytest.raises(ValueError):
        receiver.refresh(replacing=before)
    assert receiver.observe() == before


def test_threshold_and_rollback_are_distinct_from_repair(tmp_path: Path) -> None:
    corrected = invoice_csv(((I01, "999.99"), (I04, "1,000.00")))
    files = report_files(tmp_path, source_bytes=corrected)
    receiver = Consumer(files.contract, tmp_path / "recipient.sqlite")
    expected = receiver.approved(corrected)
    receiver.refresh()
    original = receiver.observe()
    assert original.queue == expected.queue == (I04,)
    assert original != expected
    files.recipient.write_bytes(corrected)
    receiver.refresh(replacing=original)
    assert receiver.consumed(expected, delivered=True)
    files.recipient.write_bytes(FULL)
    assert receiver.observe() == expected
    receiver.refresh(replacing=expected)
    assert receiver.observe() == original
    assert not receiver.consumed(expected, delivered=True)
    with pytest.raises(ValueError, match="issuer"):
        receiver.approved(FULL)


def test_empty_population_requires_an_actual_import(tmp_path: Path) -> None:
    empty = invoice_csv(())
    files = report_files(tmp_path, staged_bytes=empty, expected=())
    receiver = Consumer(files.contract, tmp_path / "recipient.sqlite")
    expected = receiver.approved(empty)
    assert isinstance(expected, Snapshot)
    assert not receiver.consumed(expected, delivered=True)
    receiver.refresh()
    assert receiver.consumed(expected, delivered=True)
