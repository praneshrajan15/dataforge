"""A publisher and a subscriber advance independently of a single local activation."""

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from dataforge.reports.continuous import Continuous
from dataforge.reports.contract import Contract, Hold
from dataforge.reports.receiver import Reader, Receiver, Release, parse
from dataforge.reports.series import Mandate, ObservationPacket
from dataforge.reports.stage import digest
from tests.reports.reference import expected
from tests.reports.test_publication import Bucket

CASES = Path(__file__).parent / "cases"


class Publisher:
    def __init__(self, path, monkeypatch, example="weekly", budget=50, coordinator=None):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        self.key = Ed25519PrivateKey.generate()
        self.root = path
        self.case = CASES / example
        self.issued = (self.case / "issued.csv").read_bytes()
        self.source = (self.case / "source.csv").read_text()
        self.feed = "f_" + uuid4().hex
        self.contract = Contract.model_validate_json(
            (self.case / "contract.json").read_bytes()
        ).model_copy(update={"feed": self.feed})
        self.store = Bucket(self.issued)
        self.store.fail = False
        self.writer = Receiver(os.environ["REPORT_TEST_DSN"])
        self.reader = Reader(os.environ["REPORT_READ_DSN"])
        self.writer.promote(Release(self.feed, "v1", "seed", None, self.issued))
        self.now = datetime.now(UTC) - timedelta(seconds=120)
        weekly = example == "weekly"
        self.grant = Mandate(
            version=1,
            stream=uuid4(),
            public_key=self.key.public_key().public_bytes_raw().hex(),
            account="example",
            container="feed",
            name="claims.csv",
            client_id=uuid4(),
            first_version="v1",
            first_period=date(2026, 9, 12) if weekly else date(2025, 2, 1),
            interval="days" if weekly else "months",
            stride=7 if weekly else 6,
            rolling=("sa", "mean4", "nsa") if weekly else ("wikipedia",),
            expires=self.now + timedelta(days=1),
            max_age_seconds=3600,
            max_releases=12,
            total_edits=budget,
            max_delta={"sa": 4000, "mean4": 1500, "nsa": 3000}
            if weekly
            else {"wikipedia": 10000000},
            allow_recovery=True,
            coordinator=coordinator,
        )
        (path / "contract.json").write_text(self.contract.model_dump_json())
        (path / "recurring.json").write_text(self.grant.model_dump_json())
        monkeypatch.setenv("DATAFORGE_IMPORT_DSN", os.environ["REPORT_TEST_DSN"])
        monkeypatch.setenv("DATAFORGE_READ_DSN", os.environ["REPORT_READ_DSN"])
        monkeypatch.setattr(Continuous, "_storage", lambda runner: self.store)
        self.original = self.store.current()
        self.packet = self.root / "latest.dfr"
        self.first = self.send(1, None)

    def send(self, n, prior, **overrides):
        payload = {
            "stream": self.grant.stream,
            "issuer": self.contract.issuer,
            "feed": self.feed,
            "basis": self.contract.basis,
            "observed": self.now + timedelta(seconds=n),
            "number": n,
            "previous": prior,
            "period": self.grant.first_period,
            "base_version": self.original.version,
            "base_sha256": digest(self.original.body),
            "facts": self.source,
        }
        message = ObservationPacket(**{**payload, **overrides}).message()
        raw = self.key.sign(message) + message
        self.packet.write_bytes(raw)
        return digest(raw)

    def runner(self):
        return Continuous(self.root)

    def enroll(self):
        runner = self.runner()
        preview = runner.connect()
        assert preview["mode"] == "shadow"
        with pytest.raises(Hold):
            runner.run()
        runner.activate(preview["identity"])
        return runner

    def refresh(self, body, *, load=True):
        prior = self.store.current()
        self.store.replace(prior, "normal", body)
        self.original = self.store.current()
        if load:
            self.writer.promote(
                Release(
                    self.feed,
                    self.original.version,
                    "normal-" + self.original.version,
                    prior.version,
                    body,
                )
            )


@pytest.fixture
def stream(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    return Publisher(tmp_path, monkeypatch)


def test_repeated_corrections_and_noop(stream):
    s = stream
    runner = s.enroll()
    assert runner.run() == "delivered"
    assert s.reader.read(s.feed).matches("v2", expected(s.case, "revised"))
    assert s.runner().run() == "delivered" and len(s.store.versions) == 2
    revised = s.source.replace("2026-09-12,2000", "2026-09-12,3000")
    second = s.send(2, s.first, facts=revised)
    assert s.runner().run() == "delivered"
    wanted = expected(s.case, "revised")
    wanted["sa", "2026-09-12"] = 199000
    wanted["mean4", "2026-09-12"] = 204250
    assert s.reader.read(s.feed).matches("v3", wanted)
    assert runner.inspect()["remaining_edits"] == 42
    third = s.send(3, second, facts=revised)
    assert runner.run() == "unchanged" and len(s.store.versions) == 3
    assert runner.inspect()["remaining_edits"] == 42
    fourth = s.send(4, third, facts=s.source)
    assert runner.run() == "delivered"
    assert s.reader.read(s.feed).matches("v4", expected(s.case, "revised"))
    with pytest.raises(Hold):
        runner.run(recover=True, confirmation=second)
    assert runner.run(recover=True, confirmation=fourth) == "recovered"
    assert s.reader.read(s.feed).matches("v5", wanted)
    assert runner.run() == "recovered" and len(s.store.versions) == 5
    assert runner.inspect()["remaining_edits"] == 40
    s.store.replace(s.store.current(), "other", s.store.current().body)
    with pytest.raises(Hold, match="confirm the previous recovery"):
        runner.run(recover=True, confirmation=fourth)
    assert len(s.store.versions) == 6


def test_signed_zero_cannot_establish_source_completeness(stream):
    """A complete roster cannot distinguish an omitted change from an honest zero."""
    s = stream
    prior = s.send(1, None, facts=s.source.replace("2026-09-05,1000", "2026-09-05,0"))
    preview = s.runner().preview()
    key = ("mean4", "2026-09-12")
    result = next(change for change in preview["changes"] if change["key"] == key)
    assert result["after"] == 203750
    assert preview["evidence"]["issuer_signature"] == "verified"
    assert preview["evidence"]["independent_source_completeness"] == "unverified"
    # The separately transcribed reference supplies a fact the packet omitted.
    reference = expected(s.case, "revised")
    assert reference[key] - result["after"] == 250
    assert len(s.store.versions) == 1 and not (s.root / ".runner").exists()
    # A fresh complete signature on a different first snapshot changes the conclusion.
    assert s.send(1, None) != prior
    assert s.enroll().run() == "delivered"
    assert s.reader.read(s.feed).matches("v2", reference)


def move_week(body):
    lines = body.decode().splitlines()
    out = [lines[0]]
    for line in lines[1:]:
        series, when, v = line.split(",")
        out.append(f"{series},{date.fromisoformat(when) + timedelta(days=7)},{v}")
    return ("\n".join(out) + "\n").encode()


def test_new_evidence_after_recovery_can_still_repair(stream, monkeypatch):
    s = stream
    runner = s.enroll()
    runner.run()
    second = s.send(2, s.first, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    runner.run()
    runner.run(recover=True, confirmation=second)
    original_get = s.store.get

    def after_expiry(version):
        assert version != "v3", "Withdrawn publisher version has expired"
        return original_get(version)

    monkeypatch.setattr(s.store, "get", after_expiry)
    third = s.send(3, second, facts=s.source.replace("2026-09-12,2000", "2026-09-12,2400"))
    assert runner.run() == "delivered"
    assert s.reader.read(s.feed).rows["mean4", "2026-09-12"] == 204100
    # The guard must survive a legitimate intervening correction.
    s.send(4, third, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    with pytest.raises(Hold, match="withdrawn"):
        s.runner().run()
    assert len(s.store.versions) == 5


@pytest.mark.parametrize("load", [True, False])
def test_new_week_after_normal_refresh(stream, load):
    s = stream
    runner = s.enroll()
    assert runner.run() == "delivered"
    issued = move_week(s.issued)
    s.refresh(issued, load=load)
    s.send(2, s.first, period=date(2026, 9, 19), facts=move_week(s.source.encode()).decode())
    assert s.runner().run() == "delivered"
    expected_rows = {
        (a, (date.fromisoformat(d) + timedelta(days=7)).isoformat()): v
        for (a, d), v in expected(s.case, "revised").items()
    }
    assert s.reader.read(s.feed).matches("v4", expected_rows)
    assert s.store.get("v3").body == issued
    assert runner.verify() == "delivered"
    if not load:
        with pytest.raises(Hold):
            runner.run(recover=True, confirmation=digest(s.packet.read_bytes()))


def test_catchup_cannot_resurrect_a_withdrawn_value_in_overlapping_week(stream):
    s = stream
    runner = s.enroll()
    runner.run()
    fresh = move_week(s.store.current().body).replace(b",207000\n", b",198000\n")
    runner.run(recover=True, confirmation=s.first)
    s.refresh(fresh, load=False)
    facts = (
        move_week(s.source.encode()).decode().replace(",1000\n", ",0\n").replace(",2000\n", ",0\n")
    )
    next_packet = s.send(2, s.first, period=date(2026, 9, 19), facts=facts)
    assert runner.preview()["action"] == "import_only"
    assert runner.preview()["withdrawn"] == [("sa", "2026-09-12")]
    with pytest.raises(Hold, match="withdrawn"):
        runner.run()
    assert s.reader.read(s.feed).version == "v3"
    runner.allow_reinstatement(next_packet)
    assert runner.run() == "replayed"
    assert s.reader.read(s.feed).matches("v4", parse(fresh))
    assert len(s.store.versions) == 4


def test_new_week_already_correct(stream):
    s = stream
    runner = s.enroll()
    runner.run()
    fresh = move_week(s.store.current().body)
    s.refresh(fresh, load=False)
    facts = (
        move_week(s.source.encode()).decode().replace(",1000\n", ",0\n").replace(",2000\n", ",0\n")
    )
    s.send(2, s.first, period=date(2026, 9, 19), facts=facts)
    assert runner.preview()["action"] == "import_only"
    assert runner.run() == "replayed"
    assert s.reader.read(s.feed).matches("v3", parse(fresh))
    assert len(s.store.versions) == 3


def test_observation_expires_while_renewing_lease(stream, monkeypatch):
    s = stream
    runner = s.enroll()
    clock = s.now + timedelta(seconds=2)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return clock

    def renew():
        nonlocal clock
        clock = s.now + timedelta(seconds=3601)
        return True

    monkeypatch.setattr("dataforge.reports.continuous.datetime", Clock)
    with pytest.raises(Hold, match="Expired evidence"):
        runner.run(authorized=renew)
    assert runner.inspect()["pending"] is None
    assert len(s.store.versions) == 1


def test_pending_and_revocation(stream):
    s = stream
    runner = s.enroll()
    s.store.fail = True
    with pytest.raises(TimeoutError):
        runner.run()
    assert runner.verify() == "unresolved"
    first = s.packet.read_bytes()
    s.send(2, s.first)
    with pytest.raises(Hold):
        runner.run()
    s.packet.write_bytes(first)
    (s.root / ".runner" / "active").unlink()
    with pytest.raises(Hold):
        runner.run()
    assert s.reader.read(s.feed).version == "v1"
    runner.activate(runner.identity)
    assert s.runner().run() == "delivered"
    assert len(s.store.versions) == 2 and runner.inspect()["remaining_edits"] == 44


def test_changed_authority_and_forks(stream):
    s = stream
    runner = s.enroll()
    runner.run()
    signed = s.packet.read_bytes()
    s.packet.write_bytes(signed.replace(b"2000", b"3000"))
    with pytest.raises(Hold):
        runner.run()
    for override in [
        {"number": 3},
        {"basis": "new_method"},
        {"period": date(2026, 10, 3)},
        {"stream": uuid4()},
        {"observed": s.now + timedelta(days=1)},
        {"observed": s.now - timedelta(hours=2)},
        {"facts": s.source.replace("2026-09-12,2000", "2026-09-12,6000")},
        {"previous": digest(b"fork")},
        {"base_version": "v2"},
        {"facts": s.source.splitlines()[0] + "\n"},
    ]:
        s.send(2, s.first, **override)
        with pytest.raises(Hold):
            s.runner().run()
    assert len(s.store.versions) == 2
    s.packet.write_bytes(signed)
    (s.root / "recurring.json").write_text(
        s.grant.model_copy(update={"total_edits": 500}).model_dump_json()
    )
    assert not runner.enabled() and not s.runner().connected()
    with pytest.raises(Hold):
        runner.run()


def test_cumulative_limit(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    s = Publisher(tmp_path, monkeypatch, budget=7)
    runner = s.enroll()
    runner.run()
    s.send(2, s.first, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    with pytest.raises(Hold, match="cumulative"):
        s.runner().run()
    assert runner.inspect()["remaining_edits"] == 1 and len(s.store.versions) == 2


def test_second_workflow_preserves_fixed_exceptions(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    s = Publisher(tmp_path, monkeypatch, "families")
    runner = s.enroll()
    runner.run()
    assert s.reader.read(s.feed).matches("v2", expected(s.case, "revised"))
    s.refresh(
        s.issued.replace(b"2025-08-01,159451000", b"2026-02-01,159451000").replace(
            b"2025-02-01", b"2025-08-01"
        )
    )
    s.send(2, s.first, period=date(2025, 8, 1), facts=s.source.replace("2025-02-01", "2025-08-01"))
    assert s.runner().run() == "delivered"
    assert s.reader.read(s.feed).rows["wikispecies", "2024-08-01"] == 159490
