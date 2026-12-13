"""Kill the runner after durable effects. Restart under the original standing authority."""

import os
import subprocess
import sys

import pytest

from dataforge.reports.continuous import Continuous
from dataforge.reports.contract import Hold
from tests.reports.crash_runner import Versions
from tests.reports.reference import expected
from tests.reports.test_continuous import Publisher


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
