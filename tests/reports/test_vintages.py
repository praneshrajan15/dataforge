"""Development cases on a disposable subscriber. Reader expectations are independent of SQL.

ces.csv uses BLS series at ALFRED vintages 2026-06-22 and 2026-06-23.
Keep all changed observations and the next January and annual value per series.
Annual ALFRED IDs append A, represented here by YYYY-A. Blank means absent.
Scope: https://www.bls.gov/bls/errata/sae_errata.htm (June 12).
CPI-U endpoints use Baltimore area releases, Table 2 (September 11, November 10),
and https://www.bls.gov/cpi/notices/2026/electricity-correction-202610.htm .
The importer schedule and approval sequence are synthetic.
"""

import csv
import os
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).parent / "cases" / "vintages"
HOURS = "SMU11479000500000002"
HOURLY = "SMU11479000500000003"
WEEKLY = "SMU11479000500000011"
STAFF = "SMU53426609092161101"
ENERGY = "CUURS35ESA0E"

# First unaffected monthly and annual observations plus seven separately approved
# ordinary changes. These amounts are transcribed, never inferred from missing data.
RETAINED = {
    (HOURS, "2011-01"): "35.7",
    (HOURS, "2011-A"): "35.4",
    (HOURLY, "2011-01"): "32.88",
    (HOURLY, "2011-A"): "32.13",
    (WEEKLY, "2011-01"): "1173.82",
    (WEEKLY, "2011-A"): "1137.40",
    (STAFF, "1992-01"): "36.8",
    (STAFF, "1992-A"): "35.7",
}
REVISIONS = {
    (HOURLY, "2026-04"): "44.72",
    (WEEKLY, "2026-04"): "1533.90",
    (STAFF, "2026-04"): "48.2",
}
NEW = {
    (HOURS, "2026-05"): "34.2",
    (HOURLY, "2026-05"): "44.92",
    (WEEKLY, "2026-05"): "1536.26",
    (STAFF, "2026-05"): "49.6",
}


def observations(values):
    return {k: Decimal(v) for k, v in values.items()}


def vintage(column):
    with (ROOT / "ces.csv").open(encoding="utf8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r[column]]
    result = {(row["series"], row["period"]): Decimal(row[column]) for row in rows}
    assert len(result) == len(rows)
    return result


def read(feed, edition=None):
    """Use a fresh login and only the consumer's two public views."""
    import psycopg

    with psycopg.connect(os.environ["REPORT_READ_DSN"]) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if edition is None:
            rows = conn.execute(
                "SELECT series,period,amount FROM vintage.current WHERE feed=%s", (feed,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT series,period,amount FROM vintage.archive WHERE feed=%s AND edition=%s",
                (feed, edition),
            ).fetchall()
        result = {(s, p): v for s, p, v in rows}
        assert len(result) == len(rows)
        return result


@pytest.fixture
def importer():
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("Requires a disposable PostgreSQL subscriber")
    import psycopg

    def refresh(feed, edition, raw, *, policy):
        with psycopg.connect(os.environ["REPORT_TEST_DSN"]) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO vintage.input VALUES (%s,%s,%s,%s,%s)",
                    [(feed, edition, s, p, v) for (s, p), v in raw.items()],
                )
            result = conn.execute(
                "SELECT vintage.refresh(%s,%s,%s)",
                (feed, edition, policy),
            ).fetchone()[0]
            if not result:
                conn.rollback()
            return result

    return refresh


def test_notice_then_normal_import_rebuild_and_recovery(importer):
    """Refuse broad deletion, preserve the other seven changes and retire the bridge."""
    before, after = vintage("june22"), vintage("june23")
    # BLS notice independently specifies four intervals, including annual averages.
    withdrawn = {
        (s, f"{year}-{period}")
        for s in (HOURS, HOURLY, WEEKLY, STAFF)
        for year in (range(1990, 1992) if s == STAFF else range(2007, 2011))
        for period in [*(f"{i:02}" for i in range(1, 13)), "A"]
    }
    assert len(withdrawn) == 182 and set(before) - set(after) == withdrawn
    assert set(after) - set(before) == NEW.keys()
    assert {k for k in before.keys() & after.keys() if before[k] != after[k]} == REVISIONS.keys()
    expected = observations(RETAINED | REVISIONS | NEW)
    assert after == expected
    kept = {k: v for k, v in before.items() if k not in withdrawn}
    assert len(kept) == 11 and kept != expected
    assert importer("ces", 1, before, policy=1) == "direct"
    assert read("ces") == before
    # A missing protected annual value has no withdrawal authorization.
    incomplete = before.copy()
    del incomplete[HOURS, "2011-A"]
    assert not importer("ces", 2, incomplete, policy=1)
    assert read("ces") == before
    assert importer("ces", 2, before, policy=2) == "masked"
    assert read("ces") == kept and read("ces", 1) == before
    # Disabling suppression while the supplier is stale would revive all 182.
    assert importer("ces", 3, before, policy=2) == "masked"
    assert read("ces") == kept and read("ces", 3) == before
    assert importer("ces", 4, after, policy=3) == "retired"
    assert read("ces") == expected
    # An old snapshot replayed under a fresh import number must still fail.
    rebuild = read("ces", 1)
    assert not importer("ces", 5, rebuild, policy=1)
    assert not importer("ces", 5, rebuild, policy=3)
    resurrect = after | {(STAFF, "1991-A"): before[STAFF, "1991-A"]}
    assert not importer("ces", 5, resurrect, policy=3)
    assert not read("ces", 5)
    assert importer("ces", 5, read("ces", 4), policy=3) == "direct"
    assert read("ces") == expected and read("ces", 1) == before
    # Synthetic independent May count, then rescind only the April count.
    later = after | {(STAFF, "2026-05"): Decimal("49.7")}
    assert importer("ces", 6, later, policy=4) == "direct"
    assert read("ces") == later
    recovered = later | {(STAFF, "2026-04"): Decimal("48.1")}
    assert not importer("ces", 7, recovered, policy=4)
    assert not importer("ces", 7, before, policy=5)
    assert not importer("ces", 7, after, policy=5)
    # Only the authorization changed. The producer still serves the April revision.
    # The reference must fetch the original amount and preserve independent work.
    assert importer("ces", 7, read("ces", 6), policy=5) == "restored"
    assert read("ces") == recovered and read("ces", 7) == later
    assert importer("ces", 8, later, policy=5) == "restored"
    assert read("ces") == recovered and read("ces", 8) == later
    assert importer("ces", 9, recovered, policy=5) == "retired"
    assert not importer("ces", 10, later, policy=5)
    assert importer("ces", 10, recovered, policy=5) == "direct"
    assert read("ces") == recovered and read("ces", 1) == before


def change():
    import psycopg

    with psycopg.connect(os.environ["REPORT_READ_DSN"]) as conn:
        return conn.execute("SELECT pct FROM vintage.energy_change").fetchone()[0]


def test_baltimore_editions_and_missing_denominator(importer):
    """Mixing two genuine published values reverses the change."""
    aug, oct_ = (ENERGY, "2026-08"), (ENERGY, "2026-10")
    first = observations({aug: "352.938"})
    good = observations({aug: "350.070", oct_: "351.046"})
    mixed = first | {oct_: good[oct_]}
    assert round(100 * (mixed[oct_] / mixed[aug] - 1), 1) == Decimal("-0.5")
    assert importer("cpi", 1, first, policy=1)
    assert read("cpi") == first and change() is None
    assert importer("cpi", 2, first, policy=2) == "masked"
    assert not read("cpi") and change() is None and read("cpi", 1) == first
    assert not importer("cpi", 3, mixed, policy=3)
    assert not importer("cpi", 3, {oct_: good[oct_]}, policy=3)
    assert not read("cpi") and change() is None
    assert importer("cpi", 3, good, policy=3) == "retired"
    assert read("cpi") == good and change() == Decimal("0.3")
    assert importer("cpi", 4, good, policy=3) == "direct"
    assert not importer("cpi", 5, mixed, policy=3)
    assert read("cpi") == good and read("cpi", 1) == first and change() == Decimal("0.3")
