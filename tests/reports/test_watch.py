"""What remains knowable after deleting the inputs?"""

from datetime import UTC, date, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dataforge.reports.contract import Hold
from dataforge.reports.evidence import Adjustment, RoundedWindow
from dataforge.reports.watch import Watch, decide, preview


@pytest.fixture
def example():
    signer = Ed25519PrivateKey.generate()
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
