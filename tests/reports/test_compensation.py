"""A later, separately approved independent edit survives reversal at the receiver."""

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from dataforge.reports.compensate import IndependentEdit, Subsequent, compensate
from dataforge.reports.contract import Contract, Hold
from dataforge.reports.publication import Permits, execute
from dataforge.reports.receiver import Reader, Receiver, Release
from dataforge.reports.stage import digest
from tests.reports.reference import expected
from tests.reports.test_publication import Bucket

CASE = Path(__file__).parent / "cases" / "families"


def test_compensate(tmp_path):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    writer = Receiver(os.environ["REPORT_TEST_DSN"])
    reader = Reader(os.environ["REPORT_READ_DSN"])
    policy = Contract.model_validate_json((CASE / "contract.json").read_bytes()).model_copy(
        update={"feed": "later"}
    )
    body = (CASE / "issued.csv").read_bytes()
    source = (CASE / "source.csv").read_bytes()
    writer.promote(Release("later", "v1", "seed", None, body))
    bucket = Bucket(body)
    bucket.fail = False

    def publish(work, contract, evidence):
        grant = Permits(
            policy=digest(contract.model_dump_json().encode()),
            predecessor=bucket.current().version,
            source=digest(evidence),
            issued=digest(bucket.current().body),
            amend=True,
            expires=datetime.now(UTC) + timedelta(minutes=5),
        )
        assert (
            execute(
                tmp_path / work,
                contract,
                evidence,
                bucket,
                writer,
                reader,
                grant,
                active=lambda: True,
            )
            == "delivered"
        )

    publish("original", policy, source)
    delivered = bucket.current()
    later = delivered.body.replace(b"3133000", b"3133001")
    assert later != delivered.body
    bucket.replace(delivered, "unrelated", later)
    writer.promote(Release("later", "v3", "unrelated", "v2", later))
    review = Subsequent(
        predecessor="v2",
        version="v3",
        sha256=digest(later),
        edition="compensating",
        independent=(
            IndependentEdit(
                series="commons",
                period=date(2025, 8, 1),
                justification="Separate series and period",
            ),
        ),
    )

    def inverse():
        return compensate(policy, body, source, delivered, bucket.current(), review)

    plan, data = inverse()
    publish("inverse", plan, data)
    assert reader.read("later").matches(
        "v4", {**expected(CASE, "issued"), ("commons", "2025-08-01"): 3133001}
    )
    with pytest.raises(Hold):
        inverse()
    review = review.model_copy(update={"version": "v4", "sha256": digest(bucket.current().body)})
    with pytest.raises(Hold, match="Overlapping"):
        inverse()
