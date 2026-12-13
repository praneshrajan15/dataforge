"""Reference reconstructions, competing histories and negative controls."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dataforge.reports.contract import Contract, Hold, discover, reconcile
from dataforge.reports.evidence import Adjustment, RoundedWindow, assess, readiness
from dataforge.reports.receiver import Reader, Receiver, Release, parse
from dataforge.reports.stage import restore, stage
from tests.reports.reference import expected

ROOT = Path(__file__).parent / "cases"


def test_confirmed_report_origin_cannot_approve_volume(tmp_path):
    from dataforge.engine.repair import ExternalFix, VerifyAndApplyRequest, verify_and_apply
    from dataforge.verifier.schema import Schema

    original = ("id,value\n" + "".join(f"r{i},17\n" for i in range(101))).encode()
    path = tmp_path / "test.csv"
    path.write_bytes(original)
    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=path,
            schema=Schema(columns={"value": "int"}),
            mode="apply",
            confirm_untrusted_write=True,
            fixes=[
                ExternalFix(row=i, column="value", expected_old_value="17", new_value="18")
                for i in range(101)
            ],
        )
    )
    assert not result.receipt.applied
    assert len(result.receipt.suggested_fixes) == 101
    assert path.read_bytes() == original


def test_invisible_changes_interact():
    w = RoundedWindow(mean=377576556, months=6, divisor=2400, unit=1000)
    a = Adjustment(id="prior", delta=-936)
    b = Adjustment(id="late", delta=-1)
    assert assess(w, [a, a]).values == (157324000,)
    assert assess(w, [b]).values == (157324000,)
    choice = assess(w, [b, a])
    assert choice.values == (157323000, 157324000)
    assert choice.threshold == 2265459333
    assert choice.question is None
    assert "2265459333" in assess(w, [a, b], allow_question=True).question
    assert assess(w, [a, b], withdraw={"prior"}).values == (157324000,)
    assert assess(w, [Adjustment(id="up", delta=13464)]).values == (157324000,)
    assert len(assess(w, [Adjustment(id="up", delta=13465)]).values) == 2
    with pytest.raises(Hold):
        assess(w, [a, Adjustment(id="prior", delta=87)])


def test_last_safe_start():
    now = datetime.now(UTC)
    assert (
        readiness(now, [now + timedelta(seconds=30), now + timedelta(seconds=15)], 15) == "at_risk"
    )
    assert readiness(now, [None], 1) == "unknown"
    assert readiness(now, [now + timedelta(hours=2)], 100) == "available"


@pytest.mark.parametrize("name", ["families", "weekly"])
def test_decision(name, tmp_path):
    case = ROOT / name
    policy = Contract.model_validate_json((case / "contract.json").read_bytes())
    original = (case / "issued.csv").read_bytes()
    source = (case / "source.csv").read_bytes()
    assert discover(original, source)["requires_confirmation"]
    decision = reconcile(policy, original, source)
    assert decision.values == expected(case, "revised")
    assert len(decision.edits) == 6 if name == "weekly" else len(decision.edits) == 1
    with pytest.raises(Hold):
        reconcile(policy, original, b"\n".join(source.splitlines()[:-1]))
    with pytest.raises(Hold):
        reconcile(policy, original.replace(b"000\n", b"001\n", 1), source)
    result = stage(tmp_path, policy, original, source)
    assert parse(result.body) == decision.values
    assert restore(tmp_path, result.txn) == original
    with pytest.raises(Exception, match="already|revert"):
        restore(tmp_path, result.txn)


def test_weekly_does_not_stop_at_headline():
    case = ROOT / "weekly"
    policy = Contract.model_validate_json((case / "contract.json").read_bytes())
    original = (case / "issued.csv").read_bytes()
    source = (case / "source.csv").read_bytes()
    incomplete = source.replace(b"sa,2026-09-05,1000", b"sa,2026-09-05,0")
    assert reconcile(policy, original, incomplete).values["mean4", "2026-09-12"] == 203750
    with pytest.raises(Hold):
        reconcile(policy, original, source.replace(b"sa,2026-09-05,1000\n", b""))


@pytest.mark.parametrize("name", ["families", "weekly"])
def test_delivery_and_recovery(name, tmp_path):
    import os

    if not os.environ.get("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    writer = Receiver(os.environ["REPORT_TEST_DSN"])
    reader = Reader(os.environ["REPORT_READ_DSN"])
    case = ROOT / name
    original = (case / "issued.csv").read_bytes()
    policy = Contract.model_validate_json((case / "contract.json").read_bytes())
    writer.promote(Release(name, "before", "first", None, original))
    result = stage(tmp_path, policy, original, (case / "source.csv").read_bytes())
    assert not reader.read(name).matches("published", expected(case, "revised"))
    writer.promote(Release(name, "published", result.txn, "before", result.body))
    assert reader.read(name).matches("published", expected(case, "revised"))
    writer.promote(
        Release(name, "recovered", "reverse", "published", restore(tmp_path, result.txn))
    )
    assert reader.read(name).matches("recovered", expected(case, "issued"))
