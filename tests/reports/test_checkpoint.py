"""A pristine old runner directory can have the wrong history even on a correct feed."""

import os

import pytest
from typer.testing import CliRunner

from dataforge.cli.report import report_app
from dataforge.reports.checkpoint import Checkpoints
from dataforge.reports.contract import Hold
from tests.reports.test_continuous import Publisher


@pytest.fixture
def witnessed(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    s = Publisher(tmp_path, monkeypatch)
    grant = s.grant.model_copy(update={"witness_checkpoints": True})
    (tmp_path / "recurring.json").write_text(grant.model_dump_json())
    runner = s.enroll()
    assert runner.run() == "delivered"
    return s, runner


def test_silent_rollback_after_identical_releases(witnessed):
    s, runner = witnessed
    stale = runner.path.read_bytes()
    second = s.send(2, s.first)
    assert runner.run() == "unchanged"
    third = s.send(3, second)
    assert runner.run() == "unchanged"
    assert runner.inspect()["sequence"] == 3
    runner.path.write_bytes(stale)
    (runner.state / "next.json").write_bytes(stale)
    s.send(4, third, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    assert s.store.current().version == s.reader.read(s.feed).version == "v2"
    with pytest.raises(Hold, match="checkpoints disagree"):
        s.runner().run()
    with pytest.raises(Hold, match="exact committed"):
        s.runner().reconcile_checkpoint()
    assert len(s.store.versions) == 2
    # Even a fresh local folder cannot mint a second allowance for this stream.
    (runner.state).rename(s.root / "prior")
    s.send(1, None)
    with pytest.raises(Hold, match="already has"):
        s.runner().connect()


@pytest.mark.parametrize("commit", [True, False])
def test_interrupted_checkpoint_never_authorizes_unconfirmed_work(witnessed, monkeypatch, commit):
    s, runner = witnessed
    s.send(2, s.first, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    append = Checkpoints.append

    def interrupted(self, parent, checksum):
        if commit:
            append(self, parent, checksum)
        raise TimeoutError("lost acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(Checkpoints, "append", interrupted)
        with pytest.raises(TimeoutError):
            runner.run()
    assert len(s.store.versions) == 2
    if commit:
        with pytest.raises(Hold, match="checkpoints disagree"):
            s.runner().verify()
        before = runner.witness.latest()
        result = CliRunner().invoke(report_app, ["reconcile-checkpoint", str(s.root)])
        assert result.exit_code == 0 and runner.witness.latest() == before
        assert s.runner().inspect()["reserved_edits"] == 2
    else:
        with pytest.raises(Hold, match="exact committed"):
            s.runner().reconcile_checkpoint()
        assert s.runner().inspect()["reserved_edits"] == 0
    assert s.runner().run() == "delivered"
    assert s.runner().inspect()["remaining_edits"] == 42
    assert len(s.store.versions) == 3


def test_copy_and_recovery(witnessed):
    import psycopg

    s, runner = witnessed
    prior = runner.witness.latest()
    with runner.witness.exclusive(), pytest.raises(Hold, match="Another follower"):
        s.runner().run()
    assert runner.run(recover=True, confirmation=s.first) == "recovered"
    assert runner.witness.latest() != prior
    assert runner.inspect()["remaining_edits"] == 44
    with pytest.raises(Hold, match="advanced"):
        runner.witness.append(prior, "e" * 64)
    with psycopg.connect(os.environ["REPORT_TEST_DSN"]) as db:
        assert db.execute(
            """SELECT count(*),max(position) FROM report.checkpoint WHERE stream=%s""",
            (s.grant.stream,),
        ).fetchone() == (5, 5)
        assert db.execute(
            """SELECT has_table_privilege('report.checkpoint','DELETE'),
                      has_table_privilege('report.checkpoint','UPDATE')"""
        ).fetchone() == (False, False)
