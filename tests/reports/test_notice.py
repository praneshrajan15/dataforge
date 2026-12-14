"""Compare two notice handlers against the same unmodified disposable vintage loader.

The authorities and CPI endpoints are those of test_vintages. This schedule is synthetic.
Each variant gets a new database, and the original reader and loader are separate logins.
"""

import json
import os
from contextlib import contextmanager
from decimal import Decimal

import pytest

ENERGY = "CUURS35ESA0E"
AUG = "2026-08"
OCT = "2026-10"
FIRST = [(AUG, Decimal("352.938"))]
CORRECTED = [(AUG, Decimal("350.070")), (OCT, Decimal("351.046"))]
MIXED = FIRST + CORRECTED[1:]
CONTROL = ("ces", "SMU53426609092161101", "2026-04", Decimal("48.1"))
NOTICE = "august-energy"


def stage(conn, edition, rows):
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO vintage.input VALUES ('cpi',%s,%s,%s,%s)",
            [(edition, ENERGY, period, amount) for period, amount in rows],
        )


def promote(conn, edition, policy):
    result = conn.execute("SELECT vintage.refresh('cpi',%s,%s)", (edition, policy)).fetchone()[0]
    if result is None:
        conn.rollback()
    return result


def current(conn):
    return conn.execute(
        "SELECT feed,series,period,amount FROM vintage.current ORDER BY feed,series,period"
    ).fetchall()


def visible(levels):
    return [CONTROL, *(("cpi", ENERGY, period, value) for period, value in levels)]


@pytest.mark.parametrize("strategy", ["cache", "switch"])
def test_notice_during_import(strategy, request):
    if not os.getenv("NOTICE_TEST_DSN"):
        pytest.skip("Requires the two disposable notice databases")
    import psycopg

    @contextmanager
    def session(*, reader=False):
        dsn = os.environ["NOTICE_READ_DSN" if reader else "NOTICE_TEST_DSN"]
        with psycopg.connect(dsn, dbname=f"notice_{strategy}") as conn:
            access = "READ ONLY" if reader else "READ WRITE"
            conn.execute(f"SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, {access}")
            conn.execute("SET LOCAL statement_timeout = '5s'")
            yield conn

    def load(edition, policy, levels):
        with session() as conn:
            stage(conn, edition, levels)
            return promote(conn, edition, policy)

    def notify(period=AUG):
        with session() as conn:
            conn.execute("SET LOCAL lock_timeout = '500ms'")
            return conn.execute(
                "SELECT vintage.withdraw(%s,%s,%s,%s)", (NOTICE, ENERGY, period, strategy)
            ).fetchone()[0]

    def observe(event, edition, policy, levels, status, pct=None):
        # Verify the ordinary view, the explicit status and the historical facts in one snapshot.
        with session(reader=True) as conn:
            who, at = conn.execute("SELECT current_user,clock_timestamp()").fetchone()
            assert who == "report_reader"
            actual = current(conn)
            assert actual == visible(levels)
            changes = conn.execute("SELECT pct FROM vintage.energy_change").fetchall()
            assert changes == [(pct,)]
            state = conn.execute(
                "SELECT edition,policy,status,notice_id,accepted_at,copied_load "
                "FROM vintage.energy_status"
            ).fetchall()
            assert len(state) == 1
            number, epoch, phase, notice_id, accepted, copy = state[0]
            assert (number, epoch, phase) == (edition, policy, status)
            assert notice_id == (NOTICE if policy >= 2 else None)
            assert (accepted is not None) == (policy >= 2)
            archive = conn.execute(
                "SELECT edition,series,period,amount FROM vintage.archive "
                "WHERE feed='cpi' ORDER BY edition,series,period"
            ).fetchall()
            # A local copy has its own load number but is never a new supplier publication.
            assert copy == (2 if strategy == "cache" and policy >= 2 else None)
            last_old = copy or 1
            assert archive == [
                (i, ENERGY, key, value)
                for i in range(1, edition + 1)
                for key, value in (FIRST if i <= last_old else CORRECTED)
            ]
            request.node.user_properties.append(
                (
                    "notice",
                    json.dumps(
                        [strategy, event, at, who, state, actual, changes[0][0], archive],
                        default=str,
                    ),
                )
            )
            return accepted

    with session() as conn:
        assert conn.execute("SELECT current_user").fetchone() == ("report_import",)
        conn.execute("INSERT INTO vintage.input VALUES (%s,1,%s,%s,%s)", CONTROL)
        assert conn.execute("SELECT vintage.refresh('ces',1,1)").fetchone() == ("direct",)
    assert load(1, 1, FIRST) == "direct"
    observe("initial", 1, 1, FIRST, "current")

    # Control: no independent notice operation. Neither failed import changes the head.
    assert load(2, 2, []) is None
    observe("empty", 1, 1, FIRST, "current")
    assert load(2, 3, CORRECTED) is None
    observe("skipped-policy", 1, 1, FIRST, "current")
    assert notify(OCT) is None
    observe("wrong-scope", 1, 1, FIRST, "current")

    masked = 2 if strategy == "cache" else 1
    with session(reader=True) as old, session() as writer:
        assert current(old) == visible(FIRST)
        # The importer has inserted its next row but has not locked the head yet.
        stage(writer, 2, FIRST)
        if strategy == "cache":
            # This writer cannot release the unique key until notify() returns.
            with pytest.raises(psycopg.errors.LockNotAvailable):
                notify()
            observe("copy-blocked", 1, 1, FIRST, "current")
            writer.rollback()
        receipt = notify()
        assert receipt is not None
        assert observe("withdrawn", masked, 2, [], "withdrawn") == receipt
        assert current(old) == visible(FIRST)
        if strategy == "switch":
            with pytest.raises(psycopg.errors.SerializationFailure):
                promote(writer, 2, 1)
            writer.rollback()

    # New sessions know nothing of the first acknowledgement. Replaying the notice
    # must return that receipt and must not advance the local load or expand scope.
    assert notify() == receipt
    assert notify(OCT) is None
    assert observe("reconnected", masked, 2, [], "withdrawn") == receipt

    replacement = masked + 1
    assert load(replacement, 2, []) is None
    assert observe("empty-again", masked, 2, [], "withdrawn") == receipt
    assert load(replacement, 3, MIXED) is None
    assert observe("mixed", masked, 2, [], "withdrawn") == receipt
    with session() as interrupted:
        stage(interrupted, replacement, CORRECTED)
        assert promote(interrupted, replacement, 3) == "retired"
        assert observe("uncommitted", masked, 2, [], "withdrawn") == receipt
        interrupted.close()  # Disconnect before commit, including the attempted retirement.
    assert observe("disconnected", masked, 2, [], "withdrawn") == receipt

    assert load(replacement, 3, CORRECTED) == "retired"
    assert observe("corrected", replacement, 3, CORRECTED, "current", Decimal("0.3")) == receipt
    assert notify() == receipt
    assert (
        observe("late-duplicate", replacement, 3, CORRECTED, "current", Decimal("0.3")) == receipt
    )
    ordinary = replacement + 1
    assert load(ordinary, 3, CORRECTED) == "direct"
    assert observe("ordinary", ordinary, 3, CORRECTED, "current", Decimal("0.3")) == receipt
    assert load(ordinary + 1, 1, FIRST) is None
    assert load(ordinary + 1, 3, MIXED) is None
    assert observe("replay-refused", ordinary, 3, CORRECTED, "current", Decimal("0.3")) == receipt
