"""Reconcile signed history even when several publications arrived while stopped."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from psycopg import Connection
from psycopg.types.json import Jsonb

from .analysis import assess
from .protocol import (
    AUDIENCES,
    authentic,
    authority,
    connection,
    fence,
    live,
    must,
    page,
    read_formats,
    retrieve,
    sha,
    verify_history,
)

Json = dict[str, Any]
DB = Connection[tuple[Any, ...]]


def discover(db: DB, grant: Json) -> list[Json]:
    """Coverage comes from the owner calendar, source checkpoint and history together."""
    moment = live(db, grant, ["read", "retain"])
    signed = next(db.execute("SELECT checkpoint FROM control"))[0]
    head = authentic(signed, grant["publisher"])
    must(head["installation"] == grant["installation"], "checkpoint identity")
    nav = page(db, grant["root"], grant)
    if nav["kind"] == "catalog":
        nav = retrieve(db, grant, nav["distribution"])
    must(nav["kind"] == "bundle" and sha(nav) == head["digest"], "catalog rollback")
    index = nav["history"]
    must(len(index) == head["count"] <= grant["limit"], "missing history")
    required = sum(at <= moment for at in grant["schedule"])
    must(len(index) >= required, "publication history incomplete")
    chain: list[Json] = []
    prev = ""
    for revision, ref in enumerate(index, 1):
        event = retrieve(db, grant, ref)
        must(
            event["rev"] == revision
            and event["previous"] == prev
            and event["at"] == grant["schedule"][revision - 1] <= moment,
            "non-contiguous or future history",
        )
        if event.get("withdraws") is not None:
            target = event["withdraws"]
            must(
                type(target) is int
                and 0 < target < revision
                and sha(chain[target - 1]) == event["withdrawn_digest"]
                and chain[target - 1]["as_of"] == event["as_of"]
                and chain[target - 1]["from"] == event["from"],
                "specific withdrawn edition",
            )
        chain.append(event)
        prev = sha(event)
    return chain


def resolve(db: DB, grant: Json, event: Json) -> Json:
    must(sha(event["prior"]) == grant["prior_hash"], "authenticated prior decisions")
    rows = read_formats(db, grant, event)
    route = event["options"]
    if event.get("lookup"):
        live(db, grant, ["lookup"])
        supplement = retrieve(db, grant, event["lookup"])
        must(
            supplement["as_of"] == event["as_of"]
            and supplement["rev"] == event["rev"]
            and supplement["until"] > live(db, grant),
            "valid allocation observation",
        )
        for key, who in supplement["assignment"].items():
            must(who in route[key], "contradictory assignment")
            route = {**route, key: [who]}
    if event.get("withdraws"):
        must(
            event["withdraws"] < event["rev"] and any(len(v) > 1 for v in route.values()),
            "reconsider withdrawn assignment",
        )
    values, explanation = assess(grant, event, rows, route)
    return {"source": sha(event), "result": values, "basis": explanation}


def verify(db: DB, grant: Json, events: list[Json]) -> dict[tuple[int, str], Json]:
    rows = db.execute(
        "SELECT r.revision,r.reader,r.packet,w.packet,r.payload FROM receipts r "
        "LEFT JOIN witnessed w USING(revision,reader) ORDER BY r.ordinal"
    ).fetchall()
    signed = []
    observed = {}
    for revision, reader, ticket, proof, payload in rows:
        record = authentic(ticket, grant["receiver"])
        must(
            (record["revision"], record["reader"]) == (revision, reader)
            and 1 <= revision <= len(events)
            and record["value"] == sha(payload)
            and record["source"] == sha(events[revision - 1]),
            "receipt identity",
        )
        if proof is not None:
            signed.append((ticket, proof))
            observed[revision, reader] = {**record, "observed": proof["body"]["at"]}
    verify_history(grant, signed)
    return observed


def coverage(db: DB, grant: Json, events: list[Json], action: str) -> Json:
    observed = verify(db, grant, events)
    required, late, missing, impacted, details = [], [], [], [], []
    outstanding, superseded = [], []
    accepted = set(db.execute("SELECT revision,reader FROM receipts"))
    for event in events:
        rev = event["rev"]
        due = event["at"] + grant["sla"]
        for reader in AUDIENCES:
            key = rev, reader
            if reader == "dashboard" and rev < len(events) and key not in accepted:
                superseded.append(rev)
                continue
            required.append(key)
            if key not in observed:
                missing.append(key)
            elif observed[key]["at"] > due:
                late.append(key)
            if key in observed and observed[key]["observed"] > due and key not in late:
                late.append(key)
        if action in ("impact", "explain", "verify", "discover"):
            plan = resolve(db, grant, event)
            if plan["basis"]["need"]:
                outstanding.append([rev, plan["basis"]["need"]])
            if action == "impact":
                impacted.append([rev, event["prior"], plan["result"]["impact"]])
            elif action in ("explain", "discover"):
                details.append([rev, plan])
            else:
                for reader in AUDIENCES:
                    if (rev, reader) in observed:
                        must(
                            observed[rev, reader]["value"] == sha(plan["result"]),
                            "delivered value differs from supported conclusion",
                        )
    if events and (len(events), "dashboard") in observed:
        board = db.execute("SELECT revision,payload FROM dashboard").fetchone()
        must(
            board
            and board[0] == len(events)
            and sha(board[1]) == observed[len(events), "dashboard"]["value"],
            "stale dashboard",
        )
    return {
        "coverage": "incomplete" if missing else "complete",
        "required": len(required),
        "unresolved_at_publication": outstanding,
        "superseded_dashboard": superseded,
        "through": len(events),
        "missing": missing,
        "late": late,
        "impact": impacted,
        "details": details,
    }


def submit(db: DB, grant: Json, event: Json, plan: Json, head: int) -> None:
    rev = event["rev"]
    with db.transaction():
        moment = fence(db, grant, rev, "publish")
        fresh = discover(db, grant)
        must(
            fresh[rev - 1] == event and len(fresh) == head and resolve(db, grant, event) == plan,
            "stale dependencies",
        )
        rights = ["calculate", "publish"]
        if rev < head or moment > event["at"] + grant["sla"]:
            rights.append("recover")
        if event.get("withdraws"):
            rights.append("withdraw")
        if not grant["pinned"]:
            rights += ["pause", "resume"]
        live(db, grant, rights)
        # The immutable request is itself the reservation and execution identity.
        # No separate debit can survive a failed enqueue.
        db.execute(
            "INSERT INTO requests VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (rev, sha(event), Jsonb(plan["result"]), Jsonb(plan["basis"]), moment, sha(grant)),
        )
        recorded = db.execute(
            "SELECT source,result FROM requests WHERE revision=%s", (rev,)
        ).fetchone()
        must(recorded == (sha(event), plan["result"]), "unchanged reservation")


def reconcile(db: DB, grant: Json, events: list[Json]) -> None:
    observed = verify(db, grant, events)
    for rev, reader in observed:
        db.execute("INSERT INTO reconciled VALUES (%s,%s) ON CONFLICT DO NOTHING", (rev, reader))
    pending = {n for (n,) in db.execute("SELECT revision FROM requests")}
    for event in reversed(events):
        if event["rev"] in pending:
            continue
        try:
            plan = resolve(db, grant, event)
            submit(db, grant, event, plan, len(events))
        except (ValueError, KeyError, InvalidSignature) as error:
            db.execute(
                "INSERT INTO gaps VALUES (%s,%s) ON CONFLICT(revision) "
                "DO UPDATE SET reason=excluded.reason",
                (event["rev"], str(error)),
            )
            continue
        db.execute("DELETE FROM gaps WHERE revision=%s", (event["rev"],))


def restricted_status(db: DB, grant: Json) -> Json | None:
    tick, revoked = next(db.execute("SELECT tick(),revoked FROM control"))
    if not revoked and tick < grant["expires"]:
        return None
    must("audit" in grant["rights"] and tick < grant["audit_until"], "status rights ended")
    counts = next(
        db.execute(
            "SELECT (SELECT count(*) FROM requests),"
            "(SELECT count(*) FROM witnessed),(SELECT count(*) FROM leases),"
            "(SELECT count(*) FROM gaps)"
        )
    )
    return {
        "coverage": "unknown",
        "state": "revoked" if revoked else "expired",
        "requests": counts[0],
        "observations": counts[1],
        "leases": counts[2],
        "holds": counts[3],
    }


def operate(root: Path, action: str, once: bool = False) -> Iterator[Json]:
    with connection(root) as db:
        grant = authority(db)
        if action == "activate":
            with db.transaction():
                fence(db, grant, 0, "activate")
                must(not discover(db, grant), "activation before publications")
                db.execute(
                    "INSERT INTO activated VALUES (true,%s) ON CONFLICT DO NOTHING", (sha(grant),)
                )
            yield {"active": sha(grant)}
            return
        if action != "discover":
            must(
                db.execute("SELECT digest FROM activated").fetchone() == (sha(grant),),
                "original activation",
            )
        while True:
            try:
                with db.transaction():
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    limited = (
                        restricted_status(db, grant) if action in ("status", "coverage") else None
                    )
                    if limited:
                        yield limited
                        return
                    events = discover(db, grant)
                    if action != "follow":
                        view = coverage(db, grant, events, action)
                        view["holds"] = db.execute("SELECT revision,reason FROM gaps").fetchall()
                if action != "follow":
                    yield view
                    return
                reconcile(db, grant, events)
            except (ValueError, KeyError, InvalidSignature) as error:
                if action != "follow" or once:
                    yield {"coverage": "unknown", "reason": str(error) or "invalid signature"}
                    return
            if once:
                yield {"state": "swept"}
                return
            time.sleep(0.18)
