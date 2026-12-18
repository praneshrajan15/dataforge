"""Durable, calendar-driven reconciliation against a synthetic PostgreSQL receiver."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.types.json import Jsonb

from ..contract import Hold
from ..stage import digest
from .catalog import Disk, authorize, calendar, check, crawl, encode, require, select
from .engine import investigate
from .language import Program
from .proof import prove
from .surfaces import read_result, sql_result

Json = dict[str, Any]
DB = Connection[tuple[Any, ...]]
Amounts = dict[str, int]
Catalog = dict[str, Json]
Strategy = Callable[[str, int, bool], tuple[Program, int]]


def connect(root: Path, readonly: bool = False) -> DB:
    require(
        os.environ.get("GITHUB_ACTIONS") == "true"
        and root.resolve() == root
        and re.fullmatch("/tmp/standing/[a-z0-9]+", str(root)),
        "disposable hosted workspace only",
    )
    conn = psycopg.connect(
        host="/tmp/standing/socket", dbname=root.name, autocommit=True, connect_timeout=4
    )
    conn.read_only = readonly
    if readonly:
        conn.execute("SET default_transaction_read_only = on")
    return conn


def environment(db: DB) -> tuple[str, int, int, bool]:
    key, minute, epoch, revoked = next(db.execute("SELECT * FROM environment"))
    return key, minute, epoch, revoked


def load(db: DB, root: Path, action: str) -> tuple[Json, int, int]:
    key, minute, epoch, revoked = environment(db)
    certificate = json.loads((root / "grant").read_text())
    grant = check(certificate, key)
    require(grant["installation"] == root.name, "installation identity")
    authorize(grant, minute, revoked, "read", "retain")
    if action == "activate":
        db.execute(
            "INSERT INTO activation VALUES(true,%s) ON CONFLICT DO NOTHING", (Jsonb(certificate),)
        )
    if action != "discover":
        bound = db.execute("SELECT certificate FROM activation").fetchone()
        require(bound and bound[0] == certificate, "original activation")
    return grant, minute, epoch


def reserve(db: DB, day: str, revision: int, proof: Json, parent: str, limit: int) -> None:
    cost = sum(v != proof["before"][k] for k, v in proof["after"].items())
    existing = db.execute(
        "SELECT release_hash,predecessor,cost FROM reservations WHERE day=%s AND revision=%s",
        (day, revision),
    ).fetchone()
    if existing:
        require(existing == (proof["release"], parent, cost), "matching reservation")
        return
    spent = next(db.execute("SELECT coalesce(sum(cost),0) FROM reservations"))[0]
    require(spent + cost <= limit, "remaining lifetime edit budget")
    db.execute(
        "INSERT INTO reservations VALUES(%s,%s,%s,%s,%s)",
        (day, revision, proof["release"], parent, cost),
    )


def disposition(db: DB, day: str, revision: int, state: str, fact: str = "") -> None:
    db.execute(
        "UPDATE obligations SET state=%s,fact=%s WHERE day=%s AND revision=%s",
        (state, fact, day, revision),
    )


def attempt(db: DB, day: str, revision: int, minute: int, event: str) -> None:
    db.execute(
        "INSERT INTO attempts(day,revision,moment,event) VALUES(%s,%s,%s,%s)",
        (day, revision, minute, event),
    )


def parent_seal(db: DB, day: str) -> tuple[int, str]:
    row = db.execute(
        "SELECT revision,seal FROM receipts WHERE day=%s ORDER BY revision DESC LIMIT 1", (day,)
    ).fetchone()
    return row or (0, "")


def acceptance(db: DB, day: str, revision: int) -> list[tuple[Any, ...]]:
    return db.execute(
        "SELECT recipient,seal,proof,artifact,accepted FROM receipts "
        "WHERE day=%s AND revision=%s ORDER BY recipient",
        (day, revision),
    ).fetchall()


def eligible(
    db: DB, root: Path, grant: Json, day: str, epoch: int, permissions: Sequence[str]
) -> int:
    # The issuer also takes this transaction lock when moving the simulated clock.
    db.execute("SELECT pg_advisory_xact_lock(98341)")
    current, minute, actual = load(db, root, "follow")
    require(grant == current and actual == epoch, "unchanged authority and evidence generation")
    authorize(current, minute, False, *permissions)
    block = db.execute("SELECT reason FROM external_state WHERE day=%s", (day,)).fetchone()
    if block:
        raise Hold(block[0])
    require(
        not db.execute(
            "SELECT 1 FROM pauses WHERE day=%s AND owner<>current_user", (day,)
        ).fetchone(),
        "independent pause",
    )
    return minute


def deliver(
    db: DB,
    root: Path,
    grant: Json,
    release: Json,
    records: Catalog,
    epoch: int,
    recovery: bool,
    strategy: Strategy | None,
) -> None:
    day, rev = release["day"], release["version"]
    proof = investigate(grant, release, records, strategy)
    rights = proof["rights"] + (["recover"] if recovery else [])
    if not grant["pinned"]:
        rights.extend(["pause", "resume"])
    with db.transaction():
        moment = eligible(db, root, grant, day, epoch, rights)
        previous, parent = parent_seal(db, day)
        require(previous + 1 == rev, "contiguous authorized revision")
        reserve(db, day, rev, proof, parent, grant["limit"])
        attempt(db, day, rev, moment, "recover" if recovery else "prepare")
        if not grant["pinned"]:
            db.execute("INSERT INTO pauses VALUES(%s,current_user) ON CONFLICT DO NOTHING", (day,))
    staged, bundle = investigate(grant, release, records, strategy, render=True)
    require(staged == proof, "identical staged dependencies")
    # A verified expression alone does not establish that the rendered edition works.
    with connect(root, True) as preview:
        for kind, artifact in bundle.items():
            require(
                read_result(preview, kind, artifact, day) == proof["after"],
                "pre-promotion consumer read for " + kind,
            )
    proof.update(parent=parent, grant=digest(encode(grant)))
    seal = digest(encode([day, rev, proof, bundle]))
    with db.transaction():
        moment = eligible(db, root, grant, day, epoch, rights)
        live, _ = crawl(Disk(root / "web"), grant, moment, epoch)
        require(
            all(live.get(url) == records[url] for url in release["content"]["links"]),
            "complete current dependency chain",
        )
        require(
            select(live, day) == release and parent_seal(db, day) == (previous, parent),
            "current predecessor and signed source",
        )
        require(not acceptance(db, day, rev), "no historical execution")
        if not grant["pinned"]:
            require(
                db.execute(
                    "SELECT 1 FROM pauses WHERE day=%s AND owner=current_user", (day,)
                ).fetchone(),
                "own active fence",
            )
        for reader, artifact in bundle.items():
            db.execute(
                "INSERT INTO receipts VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (day, rev, reader, moment, seal, Jsonb(proof), artifact),
            )
        attempt(db, day, rev, moment, "commit")
        if not grant["pinned"]:
            db.execute("DELETE FROM pauses WHERE day=%s AND owner=current_user", (day,))


def readback(root: Path, grant: Json, day: str, revision: int) -> tuple[str, Amounts]:
    """Pin one historical bundle through a fresh read-only transaction."""
    with connect(root, True) as session, session.transaction():
        session.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        accepted = acceptance(session, day, revision)
        package = {r[0]: r[3] for r in accepted}
        require(set(package) == set(grant["readers"]), "complete historical receipts")
        _, seal, proof, _, moment = accepted[0]
        require(
            all(r[1] == seal and r[2] == proof and r[4] == moment for r in accepted)
            and digest(encode([day, revision, proof, package])) == seal
            and proof["grant"] == digest(encode(grant)),
            "edition and dependency seal",
        )
        previous = acceptance(session, day, revision - 1)
        require(proof["parent"] == (previous[0][1] if previous else ""), "predecessor link")
        fields = dict(proof["program"])
        fields["join"] = tuple(fields["join"])
        program = Program(**fields)
        expected = prove(program, proof["inputs"], proof["rule"], proof["unit"], proof["pending"])
        require(expected == proof["after"], "independent projection")
        if "sql" in package:
            require(
                sql_result(program, proof["inputs"], day, proof["events"]) == package["sql"],
                "saved query identity",
            )
        for kind, artifact in package.items():
            require(read_result(session, kind, artifact, day) == expected, "reader " + kind)
        return seal, expected


def reconcile(
    db: DB,
    root: Path,
    grant: Json,
    release: Json,
    records: Catalog,
    epoch: int,
    minute: int,
    due: int,
    strategy: Strategy | None,
) -> None:
    day, rev = release["day"], release["version"]
    held = release["content"]["state"] == "withheld"
    accepted = acceptance(db, day, rev)
    if held:
        require(not accepted, "previous exposure requires withdrawal review")
        disposition(db, day, rev, "withheld", "publisher restoration notice")
        return
    if not accepted:
        stalled = db.execute(
            "SELECT 1 FROM reservations WHERE day=%s AND revision=%s", (day, rev)
        ).fetchone()
        deliver(db, root, grant, release, records, epoch, minute > due or bool(stalled), strategy)
    else:
        require(
            accepted[0][2]["release"]
            == digest(encode({k: v for k, v in release.items() if k != "epoch"})),
            "fresh immutable revision",
        )
        if next(
            db.execute("SELECT count(*) FROM observations WHERE day=%s AND revision=%s", (day, rev))
        )[0] == len(grant["readers"]):
            return
        attempt(db, day, rev, minute, "reconciled")
    seal, result = readback(root, grant, day, rev)
    with db.transaction():
        for kind in grant["readers"]:
            db.execute(
                "INSERT INTO observations VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (day, rev, kind, minute, seal, Jsonb(result)),
            )
        disposition(db, day, rev, "verified")


def sweep(
    db: DB, root: Path, grant: Json, minute: int, epoch: int, strategy: Strategy | None = None
) -> Json:
    records, excluded = crawl(Disk(root / "web"), grant, minute, epoch)
    for day, tick in reversed(list(calendar(grant, minute))):
        # Both scheduled and catch-up workers contend for the same session lock.
        db.execute("SELECT pg_advisory_lock(hashtext(%s))", (day,))
        try:
            try:
                release = select(records, day)
                rev = release["version"]
                require(type(rev) is int and 1 <= rev <= 100, "positive version")
                due = (tick if rev == 1 else release["issued"]) + grant["sla"]
                missing = None
            except Hold as exc:
                missing = str(exc)
                rev, due = 1, tick + grant["sla"]
            for kind in grant["readers"]:
                db.execute(
                    "INSERT INTO obligations VALUES(%s,%s,%s,%s,'pending','') "
                    "ON CONFLICT DO NOTHING",
                    (day, rev, kind, due),
                )
            if missing:
                raise Hold(missing)
            for older in range(1, rev):
                if acceptance(db, day, older):
                    seal, values = readback(root, grant, day, older)
                    with db.transaction():
                        for kind in grant["readers"]:
                            db.execute(
                                "INSERT INTO observations VALUES(%s,%s,%s,%s,%s,%s) "
                                "ON CONFLICT DO NOTHING",
                                (day, older, kind, minute, seal, Jsonb(values)),
                            )
                        disposition(db, day, older, "verified")
            reconcile(db, root, grant, release, records, epoch, minute, due, strategy)
        except (Hold, KeyError, ValueError, TypeError) as exc:
            disposition(db, day, rev, "hold", str(exc))
        finally:
            db.execute("SELECT pg_advisory_unlock(hashtext(%s))", (day,))
    db.execute("INSERT INTO sweeps VALUES(%s) ON CONFLICT DO NOTHING", (epoch,))
    return {"epoch": epoch, "excluded": excluded}


def report(db: DB, root: Path, grant: Json, minute: int, verify: bool, epoch: int) -> Json:
    result: list[Json] = []
    checked: dict[tuple[str, int], tuple[str, Amounts]] = {}
    gaps: list[tuple[str, str] | tuple[str, int, str]] = []
    rows = db.execute(
        "SELECT day::text,revision,recipient,due,state,fact,accepted,observed,result,seal "
        "FROM obligations LEFT JOIN receipts USING(day,revision,recipient) "
        "LEFT JOIN observations USING(day,revision,recipient,seal) ORDER BY 1,2,3"
    ).fetchall()
    expected = {(day, k) for day, _ in calendar(grant, minute) for k in grant["readers"]}
    gaps.extend(sorted(expected - {(r[0], r[2]) for r in rows if r[1] == 1}))
    roster = {(r[0], r[1], r[2]) for r in rows}
    live, _ = crawl(Disk(root / "web"), grant, minute, epoch)
    for day, _ in calendar(grant, minute):
        try:
            release = select(live, day)
            v = release["version"]
            require(type(v) is int and 1 <= v <= 100, "positive version")
            gaps.extend(
                (day, i, k)
                for i in range(1, v + 1)
                for k in grant["readers"]
                if (day, i, k) not in roster
            )
        except Hold as exc:
            gaps.append((day, str(exc)))
    if verify:
        required = set(db.execute("SELECT day::text,revision,recipient FROM receipts").fetchall())
        for d, v, _k in list(roster):
            required.update((d, i, reader) for i in range(1, v + 1) for reader in grant["readers"])
        gaps.extend(sorted(required - roster))
    for day, rev, reader, due, state, fact, at, observed, values, seal in rows:
        if verify and at is not None:
            if (day, rev) not in checked:
                checked[day, rev] = readback(root, grant, day, rev)
            require(
                checked[day, rev] == (seal, values) and state == "verified",
                "receipt and observation agreement",
            )
        if state == "verified" and at is None:
            gaps.append((day, reader))
        result.append(
            {
                "day": day,
                "revision": rev,
                "reader": reader,
                "due": due,
                "state": state,
                "fact": fact,
                "accepted": at,
                "observed": observed,
                "values": values,
                "seal": seal,
                "overdue": max(0, (at if at is not None else minute) - due)
                if state != "withheld"
                else 0,
            }
        )
    return {"outcomes": result, "gaps": gaps, "rechecked": len(checked)}


def operate(
    root: Path, action: str, once: bool = False, strategy: Strategy | None = None
) -> Iterator[Json]:
    with connect(root, action in ("discover", "status", "verify", "coverage")) as db:
        seen = None
        while True:
            grant, minute, epoch = load(db, root, action)
            if action == "activate":
                yield {"active": digest(encode(grant))}
            elif action == "discover":
                records, excluded = crawl(Disk(root / "web"), grant, minute, epoch)
                result: Json = {}
                for day, _tick in calendar(grant, minute):
                    try:
                        release = select(records, day)
                        result[day] = investigate(grant, release, records, strategy)
                    except Hold as exc:
                        result[day] = str(exc)
                yield {"assessment": result, "excluded": excluded}
            elif action in ("status", "verify", "coverage"):
                yield report(db, root, grant, minute, action == "verify", epoch)
            elif action == "follow":
                if epoch != seen:
                    yield sweep(db, root, grant, minute, epoch, strategy)
                    seen = epoch
                if not once:
                    time.sleep(0.1)
                    continue
            else:
                raise Hold("unsupported operation")
            return
