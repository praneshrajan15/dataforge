"""Adversarial boundary tests with a versioned object and real PostgreSQL."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dataforge.reports.contract import Contract, Hold
from dataforge.reports.publication import Edition, Permits, execute, inspect_history
from dataforge.reports.receiver import Reader, Receiver, Release
from dataforge.reports.stage import digest
from tests.reports.reference import expected

CASE = Path(__file__).parent / "cases" / "weekly"


class Bucket:
    def __init__(self, body):
        self.versions = [Edition("v1", "e1", None, body)]
        self.fail = True

    def current(self):
        return self.versions[-1]

    def get(self, version):
        return next(e for e in self.versions if e.version == version)

    def replace(self, prior, operation, body):
        assert self.current() == prior
        index = len(self.versions) + 1
        self.versions.append(Edition(f"v{index}", f"e{index}", operation, body))
        if self.fail:
            self.fail = False
            raise TimeoutError("ack lost after commit")


@pytest.fixture
def prepared(tmp_path, request):
    if not os.environ.get("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    feed = request.node.name
    policy = Contract.model_validate_json((CASE / "contract.json").read_bytes()).model_copy(
        update={"feed": feed}
    )
    body = (CASE / "issued.csv").read_bytes()
    source = (CASE / "source.csv").read_bytes()
    bucket = Bucket(body)
    importer = Receiver(os.environ["REPORT_TEST_DSN"])
    importer.promote(Release(feed, "v1", "seed", None, body))
    reader = Reader(os.environ["REPORT_READ_DSN"])
    permit = Permits(
        policy=digest(policy.model_dump_json().encode()),
        predecessor="v1",
        issued=digest(body),
        source=digest(source),
        expires=datetime.now(UTC) + timedelta(minutes=10),
        amend=True,
        recover=True,
    )
    return tmp_path, policy, source, bucket, importer, reader, permit


def test_lost_ack(prepared):
    work, policy, source, bucket, importer, reader, permit = prepared
    with pytest.raises(TimeoutError):
        execute(*prepared, active=lambda: True)
    assert inspect_history(work)[-1]["state"] == "publishing"
    assert reader.read(policy.feed).version == "v1"
    assert execute(*prepared, active=lambda: True) == "delivered"
    assert reader.read(policy.feed).matches("v2", expected(CASE, "revised"))
    assert execute(*prepared, active=lambda: True) == "delivered"
    assert len(bucket.versions) == 2
    assert execute(*prepared, active=lambda: True, recover=True) == "recovered"
    assert reader.read(policy.feed).matches("v3", expected(CASE, "issued"))
    assert bucket.current().body == bucket.get("v1").body
    assert execute(*prepared, active=lambda: True, recover=True) == "recovered"
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: True)


def test_disconnect_with_unresolved_publication(prepared, monkeypatch):
    from uuid import uuid4

    from dataforge.reports.runner import Binding, Runner
    from tests.reports.test_cli import run

    work, policy, source, bucket, importer, reader, permit = prepared
    monkeypatch.setenv("DATAFORGE_IMPORT_DSN", os.environ["REPORT_TEST_DSN"])
    monkeypatch.setenv("DATAFORGE_READ_DSN", os.environ["REPORT_READ_DSN"])
    monkeypatch.setattr(Runner, "_binding", lambda self: bucket)
    binding = Binding(
        account="example",
        container="feed",
        name="weekly.csv",
        client_id=str(uuid4()),
        permit=permit,
    )
    (work / "binding.json").write_text(binding.model_dump_json())
    (work / "contract.json").write_text(policy.model_dump_json())
    (work / "issued.csv").write_bytes(bucket.current().body)
    (work / "source.csv").write_bytes(source)
    runner = Runner(work)
    enrollment = runner.connect()
    assert enrollment["additional"] == 6
    runner.activate(enrollment["identity"])
    with pytest.raises(TimeoutError):
        runner.run()
    run("disconnect", str(work))
    assert not runner.enabled()
    again = Runner(work)
    enrollment = again.connect()
    assert enrollment["resume"] == "publishing"
    assert enrollment["additional"] == 0 and enrollment["reserved"] == 6
    again.activate(enrollment["identity"])
    assert again.run() == "delivered"
    assert reader.read(policy.feed).matches("v2", expected(CASE, "revised"))
    assert len(bucket.versions) == 2
    assert again.run(recover=True) == "recovered"
    run("disconnect", str(work))
    later = policy.model_copy(update={"edition": "another"})
    permit = permit.model_copy(
        update={"predecessor": "v3", "policy": digest(later.model_dump_json().encode())}
    )
    (work / "binding.json").write_text(
        binding.model_copy(update={"permit": permit}).model_dump_json()
    )
    (work / "contract.json").write_text(later.model_dump_json())
    next_runner = Runner(work)
    proposal = next_runner.connect()
    with pytest.raises(Hold, match="Cumulative"):
        next_runner.activate(proposal["identity"])
    assert not next_runner.enabled() and len(bucket.versions) == 3


def test_drift(prepared):
    work, policy, source, bucket, importer, reader, permit = prepared
    bucket.fail = False
    execute(*prepared, active=lambda: True)
    bucket.replace(bucket.current(), "other", bucket.current().body)
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: True, recover=True)
    assert bucket.current().operation == "other"
    assert reader.read(policy.feed).version == "v2"


def test_import_ack_lost_then_refresh(prepared, monkeypatch):
    work, policy, source, bucket, importer, reader, permit = prepared
    bucket.fail = False
    promote = importer.promote

    def lose_ack(item):
        assert promote(item)
        raise TimeoutError("lost after database commit")

    monkeypatch.setattr(importer, "promote", lose_ack)
    with pytest.raises(TimeoutError):
        execute(*prepared, active=lambda: True)
    assert reader.read(policy.feed).matches("v2", expected(CASE, "revised"))
    assert inspect_history(work)[-1]["state"] == "importing"
    monkeypatch.setattr(importer, "promote", promote)
    assert execute(*prepared, active=lambda: True) == "delivered"
    assert len(bucket.versions) == 2
    # The ordinary publisher advances. An old retry must never move the head back.
    next_edition = bucket.current().body
    bucket.replace(bucket.current(), "refresh", next_edition)
    promote(Release(policy.feed, "v3", "refresh", "v2", next_edition))
    assert reader.read(policy.feed).matches("v3", expected(CASE, "revised"))
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: True)
    assert reader.read(policy.feed).version == "v3"


def test_restore_ack_lost(prepared):
    work, policy, source, bucket, importer, reader, permit = prepared
    bucket.fail = False
    execute(*prepared, active=lambda: True)
    bucket.fail = True
    with pytest.raises(TimeoutError):
        execute(*prepared, active=lambda: True, recover=True)
    assert reader.read(policy.feed).version == "v2"
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: False, recover=True)
    assert execute(*prepared, active=lambda: True, recover=True) == "recovered"
    assert len(bucket.versions) == 3
    assert reader.read(policy.feed).matches("v3", expected(CASE, "issued"))


def test_revoke(prepared):
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: False)
    with pytest.raises(Hold):
        execute(
            *prepared[:-1],
            prepared[-1].model_copy(update={"expires": datetime.now(UTC)}),
            active=lambda: True,
        )
    assert len(prepared[3].versions) == 1


@pytest.mark.parametrize("change", ["pause", "competing_version"])
def test_authority_after_waiting_on_import_lock(prepared, change):
    """Wait for a real lock conflict before changing the world outside the transaction."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    import psycopg

    work, policy, _, bucket, _, reader, _ = prepared
    bucket.fail = False
    paused = Event()
    with ThreadPoolExecutor(max_workers=1) as worker:
        with psycopg.connect(os.environ["REPORT_TEST_DSN"]) as blocker:
            blocker.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (policy.feed,))
            future = worker.submit(execute, *prepared, active=lambda: not paused.is_set())
            end = time.monotonic() + 10
            while not blocker.execute(
                "SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted AND locktype='advisory' AND pg_backend_pid()=ANY(pg_blocking_pids(pid)))"
            ).fetchone()[0]:
                assert not future.done() and time.monotonic() < end
                time.sleep(0.02)
            assert bucket.current().version == "v2"
            if change == "pause":
                paused.set()
            else:
                bucket.replace(bucket.current(), "independent", bucket.current().body)
        with pytest.raises(Hold):
            future.result(timeout=10)
    assert reader.read(policy.feed).matches("v1", expected(CASE, "issued"))
    assert inspect_history(work)[-1]["state"] == "importing"
    with psycopg.connect(os.environ["REPORT_TEST_DSN"]) as db:
        assert (
            db.execute(
                "SELECT count(*) FROM report.imports WHERE feed=%s", (policy.feed,)
            ).fetchone()[0]
            == 1
        )
    if change == "pause":
        assert execute(*prepared, active=lambda: True) == "delivered"
        assert len(bucket.versions) == 2
    else:
        with pytest.raises(Hold):
            execute(*prepared, active=lambda: True)


def test_bad_chain(prepared):
    with pytest.raises(TimeoutError):
        execute(*prepared, active=lambda: True)
    path = prepared[0] / "history.json"
    path.write_text(path.read_text().replace("publishing", "delivered"))
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: True)
    assert prepared[5].read(prepared[1].feed).version == "v1"


def test_import_only(prepared):
    work, policy, source, bucket, importer, reader, permit = prepared
    from dataforge.reports.stage import stage

    external = stage(work / "external", policy, bucket.current().body, source).body
    bucket.fail = False
    bucket.replace(bucket.current(), "external", external)
    with pytest.raises(Hold):
        execute(*prepared, active=lambda: True)
    grant = permit.model_copy(
        update={
            "amend": False,
            "recover": False,
            "import_version": "v2",
            "import_digest": digest(external),
        }
    )
    with pytest.raises(Hold):
        execute(
            *prepared[:-1],
            grant.model_copy(update={"import_digest": digest(b"wrong")}),
            active=lambda: True,
        )
    for _ in range(2):
        assert execute(*prepared[:-1], grant, active=lambda: True) == "replayed"
    assert reader.read(policy.feed).matches("v2", expected(CASE, "revised"))
    with pytest.raises(Hold):
        execute(*prepared[:-1], grant, active=lambda: True, recover=True)
    assert bucket.current().operation == "external"
    assert len(bucket.versions) == 2
