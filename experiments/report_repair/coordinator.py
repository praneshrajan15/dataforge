"""Durable simulated job control and reader-owned interval acceptance."""

import os
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from rules import Block


@dataclass(frozen=True)
class Rights:
    job: str = "join"
    owner: str = "operator"
    until: int = 9
    pause: bool = True
    release: bool = True
    replay: bool = True
    lookup: bool = True


def instants(local: datetime, zone: str) -> set[datetime]:
    """Retain distinct folds. Nonexistent civil times yield no instant."""
    tz = ZoneInfo(zone)
    points = {local.replace(tzinfo=tz, fold=f).astimezone(UTC) for f in (0, 1)}
    return {t for t in points if t.astimezone(tz).replace(tzinfo=None) == local}


@contextmanager
def locked(path: Path):
    """Serialize ordinary scheduler claims, receiver decisions and maintenance holds."""
    db = sqlite3.connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def setup(path: Path, sql: str, export: str) -> None:
    with locked(path) as db:
        db.executescript("""
        CREATE TABLE heads(name PRIMARY KEY, generation, location);
        CREATE TABLE holds(job, actor, UNIQUE(job,actor));
        CREATE TABLE log(seq INTEGER PRIMARY KEY, kind, ref, detail);
        CREATE TABLE intents(op PRIMARY KEY, job, until, oldsql, oldfile, newsql, newfile);
        CREATE TABLE obligations(slot, revision, policy, source, PRIMARY KEY(slot,revision));
        CREATE TABLE running(slot, revision, worker, PRIMARY KEY(slot,revision));
        CREATE TABLE accepted(slot, revision, payload, accepted_at, PRIMARY KEY(slot,revision));
        CREATE TABLE unknown(slot, revision, PRIMARY KEY(slot,revision));
        """)
        db.executemany("INSERT INTO heads VALUES (?,?,?)",
                       [("query", 1, sql), ("file", 1, export), ("dashboard", 5, "latest"),
                        ("independent", 1, "intact")])


def log(db, event, key, detail):
    db.execute("INSERT INTO log(kind,ref,detail) VALUES(?,?,?)", (event, key, detail))


def heads(db):
    return {n: (g, p) for n, g, p in db.execute("SELECT * FROM heads")}


def start(path: Path, right: Rights, new: tuple, now: int, known: bool = True) -> None:
    """Persist intended destinations and a unique owned hold before the first effect."""
    if (not known or right.job != "join" or not right.pause or not right.release
            or now < -1 or right.until - now < 3):
        raise Block("unfenced job or insufficient reserve")
    with locked(path) as db:
        current = heads(db)
        if current["query"][0] != 1 or current["file"][0] != 1:
            raise Block("predecessor")
        db.execute("INSERT INTO intents VALUES ('op',?,?,?,?,?,?)",
                   (right.job, min(now + 10, right.until), current["query"][1],
                    current["file"][1], *new))
        db.execute("INSERT INTO holds VALUES ('join','op')")
        log(db, "pause", "op", right.owner)


def first_effect(path: Path, now: int) -> None:
    """Simulate a worker terminating after one durable switch."""
    with locked(path) as db:
        until, old, target = db.execute(
            "SELECT until,oldsql,newsql FROM intents WHERE op='op'").fetchone()
        if now >= until or not db.execute(
            "SELECT 1 FROM holds WHERE job='join' AND actor='op'").fetchone():
            raise Block("missing fence")
        if db.execute("UPDATE heads SET generation=2,location=? WHERE name='query' "
                      "AND generation=1 AND location=?", (target, old)).rowcount != 1:
            raise Block("concurrent SQL")
        log(db, "switch", "query", target)


def finish(path: Path, right: Rights, now: int, verify) -> str:
    """Complete only the still-owned operation, using actual recipient observations."""
    with locked(path) as db:
        if db.execute("SELECT 1 FROM log WHERE kind='release' AND ref='op'").fetchone():
            return "already released"
        job, until, oldfile, sql, export = db.execute(
            "SELECT job,until,oldfile,newsql,newfile FROM intents WHERE op='op'").fetchone()
        if right.job != job or not right.release or now >= min(right.until, until):
            raise Block("expired recovery")
        if not db.execute("SELECT 1 FROM holds WHERE job=? AND actor='op'", (job,)).fetchone():
            raise Block("unknown pause")
        current = heads(db)
        if current["query"] != (2, sql) or current["file"] != (1, oldfile):
            raise Block("changed head")
        verify(sql, export)
        db.execute("UPDATE heads SET generation=2,location=? WHERE name='file'", (export,))
        log(db, "switch", "file", export)
        db.execute("DELETE FROM holds WHERE job=? AND actor='op'", (job,))
        log(db, "release", "op", now)
        return "held by operator" if db.execute(
            "SELECT 1 FROM holds WHERE job=?", (job,)).fetchone() else "resumed"


def reconcile(path: Path, first: tuple, second: tuple, verify) -> None:
    """Final admission covers retries and manual starts that bypass scheduling."""
    with locked(path) as db:
        current = heads(db)
        if (db.execute("SELECT 1 FROM holds WHERE job='join'").fetchone()
                or first[0] != second[0] or first != current["query"] or second != current["file"]):
            raise Block("held or obsolete combination")
        verify(first[1], second[1])
        log(db, "combined", first[0], second[0])


def recover(path: Path, slot: int, revision: int, now: int, rights: Rights, worker: str) -> str:
    """Recover only confirmed omissions. Slot minutes are UTC offsets from 10:00."""
    with locked(path) as db:
        key = (slot, revision)
        line = db.execute("SELECT revision,policy,source FROM obligations WHERE slot=? "
                          "ORDER BY revision DESC LIMIT 1", (slot,)).fetchone()
        if not line or line[0] != revision or line[1] != "required":
            return "outside release"
        if not rights.lookup and db.execute(
                "SELECT 1 FROM unknown WHERE slot=? AND revision=?", key).fetchone():
            return "receipt required"
        if not rights.lookup:
            return "lookup forbidden"
        observed = db.execute("SELECT payload,accepted_at FROM accepted WHERE slot=? AND revision=?",
                              key).fetchone()
        if observed:
            if observed[0] != line[2]:
                raise Block("wrong accepted body")
            return "verified late" if observed[1] > slot + 5 else "verified"
        if db.execute("SELECT 1 FROM running WHERE slot=? AND revision=?", key).fetchone():
            return "pending"
        if not rights.replay or now >= rights.until or now < slot or line[2] is None:
            return "no replay authority or inputs"
        if db.execute("SELECT 1 FROM holds WHERE job IN ('join','archive')").fetchone():
            return "paused"
        # The receiver has now established terminal absence under the shared lock.
        count = db.execute("SELECT count(*) FROM log WHERE kind='request' AND ref=? "
                           "AND detail=?", key).fetchone()[0]
        if count >= 2:
            return "attempt limit"
        db.execute("INSERT INTO running VALUES(?,?,?)", (*key, worker))
        log(db, "request", slot, revision)
        log(db, "execution", slot, revision)
        db.execute("INSERT INTO accepted VALUES(?,?,?,?)", (*key, line[2], now))
        log(db, "accept", slot, revision)
        db.execute("DELETE FROM running WHERE slot=? AND revision=?", key)
        db.execute("DELETE FROM unknown WHERE slot=? AND revision=?", key)
        return "recovered late" if now > slot + 5 else "recovered"


def sweep(path: Path, now: int, rights: Rights, worker: str) -> dict:
    """Derive all due intervals from the owner's calendar, including unstarted ones."""
    with locked(path) as db:
        due = db.execute("SELECT slot,max(revision) FROM obligations WHERE slot<=? "
                         "GROUP BY slot ORDER BY slot", (now,)).fetchall()
    return {k: recover(path, *k, now, rights, worker) for k in due}


if __name__ == "__main__":
    first_effect(Path(sys.argv[1]), 0)
    os._exit(73)
