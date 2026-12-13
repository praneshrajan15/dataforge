"""Hosted reference database tests. Never target an existing deployment."""

import os
from pathlib import Path

import pytest

from dataforge.reports.receiver import ConflictError, Reader, Receiver, Release
from tests.reports.reference import expected, native

ROOT = Path(__file__).parent / "cases"


@pytest.fixture
def clients():
    if not os.environ.get("REPORT_TEST_DSN"):
        pytest.skip("Needs disposable PostgreSQL with two dedicated logins")
    return Receiver(os.environ["REPORT_TEST_DSN"]), Reader(os.environ["REPORT_READ_DSN"])


@pytest.mark.parametrize("name", ["weekly", "families"])
def test_native_roundtrip(clients, name):
    import psycopg

    writer, reader = clients
    case = ROOT / name
    before = (case / "issued.csv").read_bytes()
    after = native(case, os.environ["REPORT_TEST_DSN"])
    feed = "native-" + name
    baseline = Release(feed, "v1", "first", None, before)
    writer.promote(baseline)
    assert reader.read(feed).matches("v1", expected(case, "issued"))
    assert not reader.read(feed).matches("v2", expected(case, "revised"))
    change = Release(feed, "v2", "second", "v1", after)
    assert writer.promote(change)
    assert not writer.promote(change)
    assert reader.read(feed).matches("v2", expected(case, "revised"))
    with pytest.raises(ConflictError):
        writer.promote(Release(feed, "v3", "second", "v2", before))
    with pytest.raises(ConflictError):
        writer.promote(Release(feed, "v3", "third", "v1", before))
    assert reader.read(feed).matches("v2", expected(case, "revised"))
    writer.promote(Release(feed, "restore", "undo", "v2", before))
    assert reader.read(feed).matches("restore", expected(case, "issued"))
    with pytest.raises(ConflictError):
        writer.promote(change)
    with (
        psycopg.connect(os.environ["REPORT_READ_DSN"]) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("delete from report.data where false")


def test_corrupt_same_total(clients):
    writer, reader = clients
    body = b"series,period,value\na,2026-01-01,4\nb,2026-01-01,6\n"
    writer.promote(Release("swapped", "v1", "first", None, body))
    assert not reader.read("swapped").matches(
        "v1", {("a", "2026-01-01"): 6, ("b", "2026-01-01"): 4}
    )
    with pytest.raises(ValueError):
        writer.promote(Release("swapped", "v2", "duplicate", "v1", body + b"a,2026-01-01,5\n"))
    assert reader.read("swapped").version == "v1"
