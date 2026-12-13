"""An isolated producer signs machine observations without any runner or model credentials."""

import json
import os
from datetime import timedelta

import pytest

from dataforge.reports.contract import Hold
from dataforge.reports.issuer import ReleaseMetadata, issue
from dataforge.reports.series import decode_signed
from dataforge.reports.stage import digest
from tests.reports.test_cli import run
from tests.reports.test_continuous import Publisher


@pytest.mark.parametrize("tolerate", [False, True])
def test_follow_after_missed_revision(tmp_path, monkeypatch, tolerate):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    subscriber = tmp_path / "consumer"
    publisher = tmp_path / "publisher"
    publisher.mkdir()
    subscriber.mkdir()
    s = Publisher(subscriber, monkeypatch)
    key = tmp_path / "isolated.key"
    key.write_bytes(s.key.private_bytes_raw())
    if tolerate:
        grant = s.grant.model_copy(update={"max_superseded": 1})
        (subscriber / "recurring.json").write_text(grant.model_dump_json())
    (publisher / "issued.csv").write_bytes(s.issued)
    source = publisher / "source.csv"
    manifest = publisher / "release.json"
    latest = publisher / "latest.dfr"

    def release(counter, change):
        facts = s.source.replace("2026-09-12,2000", f"2026-09-12,{change}").encode()
        observation = ReleaseMetadata(
            stream=s.grant.stream,
            issuer=s.contract.issuer,
            feed=s.feed,
            basis=s.contract.basis,
            observed=s.now + timedelta(seconds=counter),
            period=s.grant.first_period,
            base_version="v1",
            base_sha256=digest(s.issued),
            facts_sha256=digest(facts),
        )
        source.write_bytes(facts)
        manifest.write_text(observation.model_dump_json())

    release(1, 2000)
    with monkeypatch.context() as isolated:
        isolated.delenv("DATAFORGE_READ_DSN")
        isolated.delenv("DATAFORGE_IMPORT_DSN")
        isolated.setenv("DATAFORGE_ISSUER_KEY_FILE", str(key))
        first = json.loads(run("issue", str(publisher)).stdout)["packet"]
        assert first == s.first
        assert json.loads(run("issue", str(publisher)).stdout)["packet"] == first
    s.packet.write_bytes(latest.read_bytes())
    s.enroll().run()
    release(2, 2400)
    second = issue(publisher, s.grant.public_key, s.key.sign)
    release(3, 3000)
    third = issue(publisher, s.grant.public_key, s.key.sign)
    fresh = decode_signed(latest.read_bytes(), s.grant.public_key)
    assert fresh.previous == second and fresh.supersedes == (first,)
    s.packet.write_bytes(latest.read_bytes())
    if tolerate:
        assert s.runner().run() == "delivered"
        assert s.reader.read(s.feed).rows["mean4", "2026-09-12"] == 204250
        assert len(s.store.versions) == 3
        status = s.runner().inspect()
        assert (
            status["sequence"] == 3
            and status["superseded"] == 1
            and status["remaining_edits"] == 42
        )
        assert status["latest"]["packet"] == third
    else:
        with pytest.raises(Hold, match="Missing"):
            s.runner().run()
        assert len(s.store.versions) == 2
    release(4, 3100)
    source.write_bytes(s.source.encode())
    with pytest.raises(Hold, match="Mixed"):
        issue(publisher, s.grant.public_key, s.key.sign)
    assert digest(latest.read_bytes()) == third
    with pytest.raises(Hold, match="separate"):
        issue(subscriber, s.grant.public_key, s.key.sign)
