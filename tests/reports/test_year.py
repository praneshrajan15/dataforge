"""A year of six-cell reports. Synthetic calendar replay, never a throughput benchmark."""

import csv
import io
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from dataforge.reports.contract import Contract
from dataforge.reports.receiver import Release
from dataforge.reports.stage import digest
from tests.reports.reference import native
from tests.reports.test_continuous import Publisher
from tests.reports.test_publication import Bucket


def _body(items):
    buffer = io.StringIO(newline="")
    rows = csv.writer(buffer, lineterminator="\n")
    rows.writerow(("series", "period", "value"))
    rows.writerows(items)
    return buffer.getvalue().encode()


def _observed(rows):
    return {(s, p): int(v) for s, p, v in list(csv.reader(io.StringIO(rows.decode())))[1:]}


def _week(week):
    def day(n):
        return date(2025, 9, 13) + timedelta(weeks=n)

    def baseline(n):
        return 200000 + 4 * n

    def adjustment(n):
        return 40 * ((n * 13) % 23 - 11)

    def raw(n):
        return 153000 + 11 * n

    keys = [week - 1, week]
    official = _body(
        [("sa", day(n), baseline(n)) for n in keys]
        + [("mean4", day(n), sum(baseline(j) for j in range(n - 3, n + 1)) // 4) for n in keys]
        + [("nsa", day(n), raw(n)) for n in keys]
    )
    facts = _body(
        [("sa", day(n), adjustment(n)) for n in range(week - 4, week + 1)]
        + [("nsa", day(n), raw(n) + 100 + n % 9) for n in keys]
    )
    return day(week), official, facts


def test_one_activation_for_52_weeks(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    s = Publisher(tmp_path, monkeypatch)
    start, first, _ = _week(0)
    s.feed = "year_" + s.feed
    s.store = Bucket(first)
    s.store.fail = False
    s.original = s.store.current()
    s.writer.promote(Release(s.feed, "v1", "seed", None, first))
    roster = []
    for c, ((series, when), value) in zip(s.contract.roster, _observed(first).items(), strict=True):
        assert c.series == series
        roster.append(c.model_copy(update={"period": date.fromisoformat(when), "issued": value}))
    s.contract = Contract(
        version=1,
        feed=s.feed,
        issuer="example",
        basis="training",
        edition="start",
        roster=tuple(roster),
        max_edits=6,
    )
    s.grant = s.grant.model_copy(
        update={"max_releases": 52, "total_edits": 312, "first_period": start}
    )
    (s.root / "contract.json").write_text(s.contract.model_dump_json())
    (s.root / "recurring.json").write_text(s.grant.model_dump_json())
    incumbent = tmp_path / "sql"
    incumbent.mkdir()
    previous = None
    changes = 0
    for week in range(52):
        period, before, facts = _week(week)
        if week:
            s.refresh(before, load=week % 3 != 0)
        (incumbent / "issued.csv").write_bytes(before)
        (incumbent / "source.csv").write_bytes(facts)
        expected = _observed(native(incumbent, os.environ["REPORT_TEST_DSN"]))
        changes += sum(expected[k] != v for k, v in _observed(before).items())
        previous = s.send(week + 1, previous, period=period, facts=facts.decode())
        if week == 0:
            s.enroll()
        assert s.runner().run() == "delivered"
        delivery = s.store.current()
        assert s.reader.read(s.feed).matches(delivery.version, expected)
        assert s.runner().run() == "delivered"
        assert s.store.current() == delivery
        assert s.runner().inspect()["remaining_edits"] == 312 - changes
    assert s.runner().inspect()["remaining_releases"] == 0
    assert changes == 303
    assert len(s.store.versions) == 104
    assert s.store.get("v1").body == first
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf8") as file:
            file.write("## Synthetic recurring report replay\n\n")
            file.write(
                f"1 activation · 52 editions · {changes} corrected cells · 52 duplicate checks · 52 complete subscriber matches to independent SQL.\n\n"
            )
            file.write(f"Archived first edition SHA-256 `{digest(first)}`\n\n")
