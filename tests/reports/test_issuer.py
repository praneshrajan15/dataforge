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


def test_isolated_issuer_to_follower_without_manual_copy(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    from typer.testing import CliRunner

    from dataforge.cli.report import report_app

    producer, exchange, customer = (tmp_path / name for name in ("source", "exchange", "runner"))
    for directory in (producer, exchange, customer):
        directory.mkdir()
    s = Publisher(customer, monkeypatch)
    s.packet.unlink()
    grant = s.grant.model_copy(update={"inbox": str(exchange)})
    (customer / "recurring.json").write_text(grant.model_dump_json())
    key = tmp_path / "issuer.key"
    key.write_bytes(s.key.private_bytes_raw())
    (producer / "issued.csv").write_bytes(s.issued)
    cli = CliRunner()
    for number, adjustment in enumerate((2000, 3000), 1):
        facts = s.source.replace("2026-09-12,2000", f"2026-09-12,{adjustment}").encode()
        header = ReleaseMetadata(
            stream=grant.stream,
            issuer=s.contract.issuer,
            basis=s.contract.basis,
            feed=s.feed,
            period=grant.first_period,
            observed=s.now + timedelta(seconds=number),
            base_version="v1",
            base_sha256=digest(s.issued),
            facts_sha256=digest(facts),
        )
        (producer / "source.csv").write_bytes(facts)
        (producer / "release.json").write_text(header.model_dump_json())
        with monkeypatch.context() as isolated:
            isolated.delenv("DATAFORGE_READ_DSN")
            isolated.delenv("DATAFORGE_IMPORT_DSN")
            isolated.setenv("DATAFORGE_ISSUER_KEY_FILE", str(key))
            issued = cli.invoke(report_app, ["issue", str(producer), "--outbox", str(exchange)])
            assert issued.exit_code == 0, issued.output
        assert not (producer / "latest.dfr").exists() and not s.packet.exists()
        assert not (exchange / "source.csv").exists()
        if number == 1:
            s.enroll()
        result = cli.invoke(report_app, ["follow", str(customer), "--once"])
        assert result.exit_code == 0 and json.loads(result.output)["state"] == "delivered"
        assert s.runner().inspect()["latest"]["packet"] == json.loads(issued.output)["packet"]
        assert s.reader.read(s.feed).rows["mean4", "2026-09-12"] == 203500 + adjustment // 4
    # A missing mount cannot silently switch the runner back to an older local file.
    (exchange / "latest.dfr").rename(s.packet)
    with pytest.raises(Hold):
        s.runner().run()
    with pytest.raises(Hold):
        issue(producer, s.grant.public_key, s.key.sign, outbox=customer)
    assert len(s.store.versions) == 3


@pytest.mark.parametrize("preflight", [False, True])
def test_rejected_first_issue_and_later_corrected_snapshot(tmp_path, monkeypatch, preflight):
    """Coverage before signing prevents an otherwise stranded first enrollment."""
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    import csv
    import io

    from tests.reports.reference import expected

    subscriber = tmp_path / "consumer"
    subscriber.mkdir()
    s = Publisher(subscriber, monkeypatch)
    s.packet.unlink()
    (subscriber / "recurring.json").write_text(
        s.grant.model_copy(update={"max_superseded": 1}).model_dump_json()
    )
    publisher = tmp_path / "publisher"
    publisher.mkdir()
    (publisher / "issued.csv").write_bytes(s.issued)
    key = tmp_path / "isolated.key"
    key.write_bytes(s.key.private_bytes_raw())

    def publish(facts, second):
        metadata = ReleaseMetadata(
            stream=s.grant.stream,
            issuer=s.contract.issuer,
            feed=s.feed,
            basis=s.contract.basis,
            observed=s.now + timedelta(seconds=second),
            period=s.grant.first_period,
            base_version="v1",
            base_sha256=digest(s.issued),
            facts_sha256=digest(facts.encode()),
        )
        (publisher / "source.csv").write_text(facts, newline="")
        (publisher / "release.json").write_text(metadata.model_dump_json())
        with monkeypatch.context() as isolated:
            isolated.delenv("DATAFORGE_READ_DSN")
            isolated.delenv("DATAFORGE_IMPORT_DSN")
            isolated.setenv("DATAFORGE_ISSUER_KEY_FILE", str(key))
            packet = json.loads(run("issue", str(publisher)).stdout)["packet"]
        s.packet.write_bytes((publisher / "latest.dfr").read_bytes())
        return packet

    bad = s.source.replace("2026-09-05,1000", "2026-09-05,0")
    if preflight:
        # Separate cut of the published net changes, before the signing transform.
        # An ID count would accept both inputs. A shared extractor would defeat this check.
        def matches_register(facts):
            rows = [
                (row["period"], int(row["value"]))
                for row in csv.DictReader(io.StringIO(facts))
                if row["series"] == "sa"
            ]
            return sorted(rows) == [
                ("2026-08-15", 0),
                ("2026-08-22", 0),
                ("2026-08-29", 0),
                ("2026-09-05", 1000),
                ("2026-09-12", 2000),
            ]

        assert not matches_register(bad)
        assert not (publisher / "latest.dfr").exists()
        assert matches_register(s.source)
        publish(s.source, 2)
        assert decode_signed(s.packet.read_bytes(), s.grant.public_key).number == 1
        assert s.enroll().run() == "delivered"
        assert s.reader.read(s.feed).matches("v2", expected(s.case, "revised"))
        return
    first = publish(bad, 1)
    preview = s.runner().preview()
    assert (
        next(c["after"] for c in preview["changes"] if c["key"] == ("mean4", "2026-09-12"))
        == 203750
    )
    second = publish(s.source, 2)
    packet = decode_signed(s.packet.read_bytes(), s.grant.public_key)
    assert first != second and packet.previous == first and packet.number == 2
    with pytest.raises(Hold, match="Missing, replayed or forked"):
        s.runner().connect()
    assert len(s.store.versions) == 1
    assert s.reader.read(s.feed).matches("v1", expected(s.case, "issued"))
