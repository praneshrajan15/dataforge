"""Kill the runner after durable effects. Restart under the original standing authority."""

import os
import subprocess
import sys
from datetime import date

import pytest

from dataforge.reports.continuous import Continuous
from dataforge.reports.contract import Hold
from dataforge.reports.publication import inspect_history
from dataforge.reports.receiver import Receiver, Release, parse
from tests.reports.crash_runner import Versions
from tests.reports.reference import expected
from tests.reports.test_continuous import Publisher, move_week


@pytest.fixture
def real(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    s = Publisher(tmp_path, monkeypatch)
    path = tmp_path / "versions"
    path.mkdir()
    fs = Versions(path)
    fs.append("v1", None, s.issued)
    monkeypatch.setattr(Continuous, "_storage", lambda self: fs)
    s.enroll()
    return s, fs


def crash(s, phase, action="forward"):
    completed = subprocess.run(
        [sys.executable, "-m", "tests.reports.crash_runner", str(s.root), phase, action],
        capture_output=True,
        text=True,
        timeout=35,
    )
    assert completed.returncode == 86, completed.stderr


@pytest.mark.parametrize(
    "phase",
    [
        "reserved",
        "prepared",
        "publishing",
        "storage",
        "importing",
        "subscriber",
        "delivered",
        "checkpoint",
    ],
)
def test_hard_exit(real, phase):
    s, fs = real
    crash(s, phase)
    assert s.runner().run() == "delivered"
    assert s.runner().verify() == "delivered"
    assert s.reader.read(s.feed).matches("v2", expected(s.case, "revised"))
    assert fs.current().version == "v2"
    assert s.runner().inspect()["remaining_edits"] == 44


@pytest.mark.parametrize(
    "phase", ["restoring", "storage", "restoring_reader", "subscriber", "recovered"]
)
def test_restore_interruption(real, phase):
    s, fs = real
    s.runner().run()
    crash(s, phase, "recover")
    with pytest.raises(Hold):
        s.runner().run()
    assert s.runner().run(recover=True, confirmation=s.first) == "recovered"
    assert s.reader.read(s.feed).matches("v3", expected(s.case, "issued"))
    assert fs.current().body == s.issued and s.runner().inspect()["remaining_edits"] == 44


def test_lost_confirmation_and_newer_evidence(real):
    s, fs = real
    crash(s, "subscriber")
    assert s.runner().verify() == "unresolved"
    assert s.reader.read(s.feed).version == "v2"
    s.send(2, s.first, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    assert s.runner().run() == "delivered"
    assert fs.current().version == "v3"
    assert s.reader.read(s.feed).rows["mean4", "2026-09-12"] == 204250
    assert s.runner().inspect()["remaining_edits"] == 42


def test_uncommitted_import_cannot_be_inferred(real):
    s, fs = real
    crash(s, "importing")
    s.send(2, s.first)
    with pytest.raises(Hold, match="Unconfirmed"):
        s.runner().run()
    assert fs.current().version == "v2" and s.reader.read(s.feed).version == "v1"
    assert s.runner().inspect()["sequence"] == 0


@pytest.fixture
def catchup(real):
    """The publisher's next weekly version is correct. PostgreSQL is one edition behind."""
    s, fs = real
    assert s.runner().run() == "delivered"
    fs.append("v3", "ordinary-refresh", move_week(fs.current().body))
    s.original = fs.current()
    facts = (
        move_week(s.source.encode()).decode().replace(",1000\n", ",0\n").replace(",2000\n", ",0\n")
    )
    period = date(2026, 9, 19)
    packet = s.send(2, s.first, period=period, facts=facts)
    assert s.runner().preview()["action"] == "import_only"
    return s, fs, packet, period, facts


@pytest.mark.parametrize("phase", ["subscriber", "replayed"])
def test_catchup_acknowledged_after_packet_replacement(catchup, phase, monkeypatch):
    s, fs, packet, period, facts = catchup
    crash(s, phase)
    assert s.runner().verify() == "unresolved"
    assert s.reader.read(s.feed).matches("v3", parse(fs.current().body))
    s.send(3, packet, period=period, facts=facts)

    def reject_retry(*args, **kwargs):
        pytest.fail("A newer observation cannot authorize retry of the previous import")

    monkeypatch.setattr(Receiver, "promote", reject_retry)
    monkeypatch.setattr(fs, "replace", reject_retry)
    runner = s.runner()
    assert runner.run() == "unchanged"
    assert [h.result for h in runner._load().completed] == ["delivered", "replayed", "unchanged"]
    assert runner.inspect()["remaining_edits"] == 44
    history = inspect_history(runner.state / "cycles" / packet)
    assert [row["state"] for row in history] == ["replaying", "replayed"]


@pytest.mark.parametrize("other_import", [False, True])
def test_catchup_needs_its_own_committed_operation(catchup, other_import):
    s, fs, packet, period, facts = catchup
    crash(s, "replaying")
    if other_import:
        # Identical version, parent and rows from an independent import do not prove our commit.
        s.writer.promote(Release(s.feed, "v3", "unrelated", "v2", fs.current().body))
    s.send(3, packet, period=period, facts=facts)
    runner = s.runner()
    with pytest.raises(Hold, match="Unconfirmed interrupted subscriber catch-up"):
        runner.run()
    assert s.reader.read(s.feed).version == ("v3" if other_import else "v2")
    assert runner.inspect()["sequence"] == 1
    assert runner.inspect()["pending"]["packet"] == packet
    assert runner.inspect()["remaining_edits"] == 44
    assert inspect_history(runner.state / "cycles" / packet)[-1]["state"] == "replaying"
