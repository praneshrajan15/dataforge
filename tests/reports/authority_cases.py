"""Replay fixed synthetic publisher fixtures, without a competitor or a trial draw."""

import importlib
import sys
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from dataforge.reports.assurance import worker as allocation
from dataforge.reports.assurance.protocol import sha, sign
from dataforge.reports.autonomous import worker as standing
from dataforge.reports.contract import Hold
from dataforge.reports.investigation import transport
from experiments.outcome_assurance import publisher, services
from experiments.standing_reports.publisher import Publisher, history

MEDIA = ["csv", "sql", "xlsx"]
FIXTURES = Path(__file__).resolve().parents[2] / "experiments"


def run(worker, root, action):
    (observation,) = worker.operate(root, action, once=True)
    return observation


def test_independent_readers_and_immutable_replay():
    root = Path("/tmp/standing/synthetic")
    (root / "web").mkdir(parents=True)
    series = history("controls", MEDIA, False)
    source = Publisher(root, MEDIA, False, series)
    source.advance(21, 1)
    with psycopg.connect(dbname=root.name, autocommit=True) as db:
        db.execute((FIXTURES / "standing_reports/schema.sql").read_text())
        owner = source.owner.public_key().public_bytes_raw().hex()
        db.execute("INSERT INTO environment VALUES(%s,21,1,false)", (owner,))
        discovery = run(standing, root, "discover")
        assert len(discovery["excluded"]) == 3
        proof = discovery["assessment"][series[2]["day"]]
        assert proof["rule"] == "gross" and proof["unit"] == 100
        assert proof["after"]["bay"] == proof["before"]["bay"]
        assert not db.execute("SELECT * FROM reservations").fetchall()
        assert run(standing, root, "activate")["active"]
        run(standing, root, "follow")
        rows = db.execute("SELECT * FROM receipts ORDER BY day,revision,recipient").fetchall()
        view = run(standing, root, "verify")
        assert view["rechecked"] >= 1 and len(rows) >= 3, view
        assert {r["reader"] for r in view["outcomes"]} == set(MEDIA)
        run(standing, root, "follow")
        assert (
            db.execute("SELECT * FROM receipts ORDER BY day,revision,recipient").fetchall() == rows
        )
        db.execute("UPDATE environment SET revoked=true, epoch=2")
        with pytest.raises(Hold, match="active grant"):
            run(standing, root, "follow")
        assert (
            db.execute("SELECT * FROM receipts ORDER BY day,revision,recipient").fetchall() == rows
        )


def receive(db, root, issuer, grant, rev):
    row = db.execute("SELECT * FROM requests WHERE revision=%s", (rev,)).fetchone()
    assert row, db.execute("SELECT * FROM gaps").fetchall()
    services.consume(db, grant, issuer.receiver, row)
    services.observe(root, grant, issuer.witness)
    saved = db.execute("SELECT payload FROM editions WHERE revision=%s", (rev,)).fetchone()
    assert saved and saved[0] == row[2]
    return saved[0]


def initialize(db):
    # Use the deterministic publisher clock so correctness is independent of runner speed.
    for folder in ("outcome_assurance", "adaptive_investigation"):
        db.execute((FIXTURES / folder / "schema.sql").read_text())


def test_joint_transfer_uncertainty_withdrawal_and_revocation():
    root = Path("/tmp/assurance/syntheticallocation")
    root.mkdir()
    issuer = publisher.Issuer("audit", MEDIA, False, True)
    with psycopg.connect(dbname=root.name, autocommit=True) as db:
        initialize(db)
        feed = issuer.install(db)
        assert run(allocation, root, "activate")["active"]
        editions = []
        for revision, moment in enumerate(publisher.TIMES, 1):
            db.execute("UPDATE control SET moment=%s", (moment,))
            feed.issue(revision)
            result = run(allocation, root, "follow")
            assert result == {"state": "swept"}, result
            editions.append(receive(db, root, issuer, feed.grant, revision))
        assert editions[0]["total"] == editions[1]["total"]
        assert editions[0]["exact"] and not editions[1]["exact"]
        assert len(editions[-1]["exact"]) == 2
        assert run(allocation, root, "impact")["coverage"] == "complete"
        assert run(allocation, root, "verify")["coverage"] == "complete"
        db.execute("UPDATE control SET revoked=true")
        assert run(allocation, root, "status")["state"] == "revoked"
        assert run(allocation, root, "follow")["coverage"] == "unknown"
        assert db.execute("SELECT payload FROM editions WHERE revision=1").fetchone() == (
            editions[0],
        )


def test_adaptive_evidence_and_tampered_reply(monkeypatch):
    monkeypatch.setitem(sys.modules, "publisher", publisher)
    scenarios = importlib.import_module("experiments.adaptive_investigation.scenarios")
    history = scenarios.History("audit", MEDIA, True, True)
    root = Path("/tmp/assurance/inquirytest")
    root.mkdir()
    with psycopg.connect(dbname=root.name, autocommit=True) as db:
        initialize(db)
        feed = history.install(db)
        assert run(transport, root, "activate")["activated"]
        for rev, at in enumerate(scenarios.TIMES[:4], 1):
            db.execute("UPDATE control SET moment=%s", (at,))
            history.publish(feed, rev)
            for _ in range(9):
                sweep = run(transport, root, "follow")
                assert sweep == {"swept": True}, sweep
                pending = db.execute(
                    "SELECT step,question FROM inquiries LEFT JOIN replies USING(revision,step) "
                    "WHERE revision=%s AND answer IS NULL",
                    (rev,),
                ).fetchone()
                if not pending:
                    break
                step, query = pending
                key = query["key"]
                facts, hidden = history.events[rev - 1][4:6]
                fact = facts[key]
                assert fact["state"] == "active"
                assert fact["purpose"] == feed.grant["investigation"]["purpose"]
                end = max(query["at"], fact["opens"]) + fact["delay"]
                answer = {
                    "step": step,
                    "grant": sha(feed.grant),
                    "request": sha(query),
                    "key": key,
                    "bit": hidden[key],
                    "at": end,
                    "cost": fact["cost"],
                }
                db.execute("UPDATE control SET moment=%s", (end,))
                db.execute(
                    "INSERT INTO replies VALUES(%s,%s,%s)",
                    (rev, step, Jsonb(sign(history.broker, answer))),
                )
            receive(db, root, history.issuer, feed.grant, rev)
        proof = run(transport, root, "impact")
        assert proof["coverage"] == "complete" and proof["assessments"], proof
        assert 0 < proof["spent"] <= feed.grant["investigation"]["budget"]
        assert run(transport, root, "verify")["coverage"] == "complete"
        db.execute("UPDATE replies SET answer=jsonb_set(answer,'{body,cost}','0')")
        assert run(transport, root, "verify")["coverage"] == "unknown"
