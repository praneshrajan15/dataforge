"""What remains knowable after deleting the inputs?"""

from datetime import UTC, date, datetime, timedelta

import pytest

from dataforge.reports.contract import Hold
from dataforge.reports.evidence import Adjustment, RoundedWindow
from dataforge.reports.watch import Watch, decide, preview


@pytest.fixture
def example():
    signer = pytest.importorskip(
        "cryptography.hazmat.primitives.asymmetric.ed25519"
    ).Ed25519PrivateKey.generate()
    now = datetime(2026, 12, 1, tzinfo=UTC)
    w = Watch(
        group="audience",
        series="devices",
        periods=tuple(date(2026, i, 1) for i in range(1, 7)),
        window=RoundedWindow(mean=377576556, months=6, divisor=2400, unit=1000),
        changes=(Adjustment(id="earlier", delta=-936), Adjustment(id="later", delta=-1)),
        loss=now + timedelta(hours=1),
        valid_until=now + timedelta(days=3),
        budget_seconds=30,
        public_key=signer.public_key().public_bytes_raw().hex(),
        approved_threshold=2265459333,
    )
    return now, signer, w


@pytest.mark.parametrize(("offset", "expected"), [(-3, 157323000), (0, 157324000)])
def test_after_loss(example, tmp_path, offset, expected):
    now, issuer, w = example
    assert preview(w)["histories"] == [1, 6]
    key = b"k" * 32
    with pytest.raises(Hold, match="Disclosure"):
        decide(
            w, tmp_path, key, now=lambda: now, fetch=lambda: pytest.fail("read before permission")
        )
    w = w.model_copy(update={"min_histories": 1})
    source = tmp_path / "original.csv"
    body = "series,period,value\n" + "".join(
        f"devices,{d},{377576556 + (offset if i == 0 else 0)}\n" for i, d in enumerate(w.periods)
    )
    source.write_bytes(body.encode())

    def fetch():
        raw = source.read_bytes()
        return raw, issuer.sign(w.message(raw))

    assert decide(w, tmp_path, key, now=lambda: now, fetch=fetch) == expected
    source.unlink()
    assert decide(w, tmp_path, key, now=lambda: w.loss, fetch=fetch) == expected
    ledger = tmp_path / "audience.json"
    assert "377576" not in ledger.read_text()
    with pytest.raises(Hold, match="further disclosure"):
        decide(
            w.model_copy(update={"approved_threshold": 2265459334}), tmp_path, key, now=lambda: now
        )
    with pytest.raises(Hold, match="expired"):
        decide(w, tmp_path, key, now=lambda: w.valid_until)
    assert '"expired"' in ledger.read_text()


def test_no_unverified_or_incomplete_answer(example, tmp_path):
    now, issuer, w = example
    w = w.model_copy(update={"min_histories": 1})
    data = b"series,period,value\ndevices,2026-01-01,377576556\n"
    for proof, message in [(b"invalid", "Unverified"), (issuer.sign(w.message(data)), "Missing")]:
        with pytest.raises(Hold, match=message):
            decide(w, tmp_path, b"k" * 32, now=lambda: now, fetch=lambda proof=proof: (data, proof))
    with pytest.raises(Hold, match="safe start"):
        decide(
            w,
            tmp_path,
            b"k" * 32,
            now=lambda: w.loss - timedelta(seconds=30),
            fetch=lambda: pytest.fail(),
        )
    assert not (tmp_path / "audience.json").exists()
    easy = w.model_copy(update={"changes": w.changes[:1]})
    assert decide(easy, tmp_path, b"k" * 32, now=lambda: w.loss) == 157324000


@pytest.mark.parametrize("offset", [-2, 0])
def test_unforeseen_revision_after_loss(example, tmp_path, monkeypatch, offset):
    """A prospective -938 result can resolve a later -939 without learning a unique total."""
    import os
    from uuid import uuid4

    from dataforge.reports.contract import Cell, Contract, Rule
    from dataforge.reports.publication import Permits
    from dataforge.reports.receiver import Reader, Receiver, Release, parse
    from dataforge.reports.runner import Binding, Runner, read_inputs
    from dataforge.reports.stage import digest
    from dataforge.reports.watch import Revision
    from tests.reports.test_publication import Bucket

    if not os.environ.get("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    _, issuer, w = example
    now = datetime.now(UTC)
    w = w.model_copy(
        update={
            "loss": now - timedelta(minutes=2),
            "valid_until": now + timedelta(hours=1),
            "approved_threshold": 2265459334,
            "changes": (Adjustment(id="prospective", delta=-938),),
        }
    )
    assert preview(w)["histories"] == [2, 5]
    assert preview(w)["state"] == "permitted"
    key = os.urandom(32)
    monkeypatch.setenv("DATAFORGE_WATCH_KEY", key.hex())
    monkeypatch.setenv("DATAFORGE_WATCH_LEDGER", str(tmp_path))
    monkeypatch.setenv("DATAFORGE_IMPORT_DSN", os.environ["REPORT_TEST_DSN"])
    monkeypatch.setenv("DATAFORGE_READ_DSN", os.environ["REPORT_READ_DSN"])
    before = now - timedelta(hours=1)
    raw = tmp_path / "observations.csv"
    raw.write_text(
        "series,period,value\n"
        + "".join(
            f"devices,{d},{377576556 + (offset if i == 0 else 0)}\n"
            for i, d in enumerate(w.periods)
        )
    )
    decide(
        w,
        tmp_path,
        key,
        now=lambda: before,
        fetch=lambda: (raw.read_bytes(), issuer.sign(w.message(raw.read_bytes()))),
    )
    raw.unlink()
    prior = b"series,period,value\naudience,2026-06-01,157324000\nprotected,2026-06-01,159490\n"
    contract = Contract(
        version=1,
        feed="postloss",
        issuer="example",
        basis="rounded",
        edition="next",
        roster=(
            Cell(
                series="audience",
                period=w.periods[-1],
                issued=157324000,
                rule=Rule(source=w.series, op="replace", rounding="exact"),
            ),
            Cell(series="protected", period=w.periods[-1], issued=159490),
        ),
        max_edits=1,
    )
    rev = Revision(policy=w.identity, changes=(Adjustment(id="new", delta=-939),))
    for name, model in [("contract", contract), ("revision", rev), ("watch", w)]:
        (tmp_path / (name + ".json")).write_text(model.model_dump_json())
    (tmp_path / "issued.csv").write_bytes(prior)
    if offset == 0:
        with pytest.raises(Hold, match="Surviving evidence"):
            read_inputs(tmp_path)
        return
    expected = b"series,period,value\ndevices,2026-06-01,157323000\n"
    assert read_inputs(tmp_path)[2] == expected
    permit = Permits(
        policy=digest(contract.model_dump_json().encode()),
        issued=digest(prior),
        source=digest(expected),
        predecessor="v1",
        expires=now + timedelta(minutes=10),
        amend=True,
        recover=True,
    )
    binding = Binding(
        account="example",
        container="feed",
        name="synthetic.csv",
        client_id=str(uuid4()),
        permit=permit,
    )
    (tmp_path / "binding.json").write_text(binding.model_dump_json())
    bucket = Bucket(prior)
    bucket.fail = False
    monkeypatch.setattr(Runner, "_binding", lambda self: bucket)
    Receiver(os.environ["REPORT_TEST_DSN"]).promote(Release("postloss", "v1", "seed", None, prior))
    reader = Reader(os.environ["REPORT_READ_DSN"])
    runner = Runner(tmp_path)
    runner.activate(runner.connect()["identity"])
    assert runner.run() == "delivered"
    assert reader.read("postloss").matches(
        "v2", {("audience", "2026-06-01"): 157323000, ("protected", "2026-06-01"): 159490}
    )
    assert Runner(tmp_path).run(recover=True) == "recovered"
    assert reader.read("postloss").matches("v3", parse(prior))
