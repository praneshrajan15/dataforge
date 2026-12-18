"""Disposable grant, evidence ledger and delivery adapter shared by both planners."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from psycopg import Connection
from psycopg.types.json import Jsonb

from ..assurance.protocol import (
    authentic,
    authority,
    connection,
    fence,
    live,
    must,
    read_formats,
    retrieve,
    sha,
)
from ..assurance.worker import discover, verify
from .audit import certify

Json = dict[str, Any]
DB = Connection[tuple[Any, ...]]
Catalog = dict[str, Json]
Score = tuple[int, ...]
Worlds = dict[Score, Score]
Plans = tuple[Callable[..., Worlds], Callable[..., Json], Callable[..., tuple[Json, Json]]]


def catalog(db: DB, grant: Json, event: Json) -> Catalog:
    policy = grant["investigation"]
    must(
        event["definition"] == grant["definition"]
        and event["as_of"] == grant["effective"]
        and event["from"] == grant["parent"]
        and sha(event["prior"]) == grant["prior_hash"]
        and event["due"] == {p["id"]: event["at"] + p["within"] for p in event["prior"]},
        "owner confirmation required",
    )
    directory = retrieve(db, grant, event["directory"])
    must(
        directory["kind"] == "registers"
        and directory["rev"] == event["rev"]
        and len(directory["links"]) <= 8,
        "source scope",
    )
    facts = {}
    for ref in directory["links"]:
        f = retrieve(db, grant, ref)
        key = f["id"]
        must(
            isinstance(key, str)
            and key not in facts
            and f["kind"] in policy["sources"]
            and f["period"] == event["as_of"]
            and f["edition"] == event["rev"]
            and f["published"] == event["at"]
            and f["origin"] == grant["publisher"]
            and all(type(f[x]) is int for x in ("delay", "cost", "opens", "until", "retain"))
            and 0 < f["cost"] <= 8
            and 0 < f["delay"] <= 8
            and f["opens"] >= event["at"],
            "untrusted evidence",
        )
        facts[key] = f

    def validate(term: str | list[Any], depth: int) -> None:
        must(depth <= 8, "unsupported dependency depth")
        if isinstance(term, list):
            must(len(term) == 3 and term[0] in facts, "unsupported predicate")
            validate(term[1], depth + 1)
            validate(term[2], depth + 1)
        else:
            must(term in grant["successors"], "unauthorized terminal")

    for expr in event["rules"].values():
        validate(expr, 0)
    must(
        set(event["bounds"]) <= set(grant["successors"])
        and set(event["together"]) <= set(event["rules"])
        and set(event["rules"]) == set(event["options"]),
        "unresolved component identity",
    )
    return facts


def ledger(db: DB, grant: Json, event: Json, facts: Catalog) -> tuple[list[Json], str, Json | None]:
    entries = db.execute(
        "SELECT step,question,answer FROM inquiries LEFT JOIN replies "
        "USING(revision,step) WHERE revision=%s ORDER BY step",
        (event["rev"],),
    )
    observations = []
    last = ""
    waiting = None
    for i, (step, query, packet) in enumerate(entries, 1):
        must(
            not waiting
            and step == i
            and query["event"] == sha(event)
            and query["previous"] == last
            and query["grant"] == sha(grant)
            and query["plan"]
            == sha(
                next(db.execute("SELECT proof FROM strategies WHERE revision=%s", (event["rev"],)))[
                    0
                ]
            )
            and query["source"] == sha(facts[query["key"]]),
            "evidence chain",
        )
        if packet is None:
            waiting = query
            continue
        obs = authentic(packet, grant["investigation"]["key"])
        must(
            obs["request"] == sha(query)
            and obs["key"] == query["key"]
            and obs["step"] == i
            and obs["grant"] == sha(grant),
            "misbound reply",
        )
        observations.append(obs)
        last = sha(packet)
    return observations, last, waiting


def reason(
    facts: Catalog, grant: Json, missing: list[str], clock: int, budget: int, deadline: int
) -> list[str]:
    reasons = set()
    for key in missing:
        f = facts[key]
        if f["purpose"] != grant["investigation"]["purpose"] or f["retain"] < grant["audit_until"]:
            reasons.add("authority")
        elif f["state"] != "active":
            reasons.add("unavailable")
        elif max(clock, f["opens"]) + f["delay"] >= min(f["until"], grant["expires"]):
            reasons.add("expired")
        elif max(clock, f["opens"]) + f["delay"] > deadline:
            reasons.add("deadline")
        elif budget < f["cost"]:
            reasons.add("budget")
        else:
            reasons.add("no further guaranteed gain")
    return sorted(reasons)


def allowance(db: DB, grant: Json, rev: int) -> int:
    policy = grant["investigation"]
    used = next(
        db.execute(
            "SELECT coalesce(sum((answer->'body'->>'cost')::int),0) "
            "FROM replies WHERE revision<>%s",
            (rev,),
        )
    )[0]
    return int(min(policy["caps"][rev - 1], policy["budget"] - used))


def advance(db: DB, grant: Json, event: Json, adapters: Plans) -> bool:
    project, plan, report = adapters
    rev = event["rev"]
    now = fence(db, grant, rev, "calculate")
    if db.execute("SELECT 1 FROM requests WHERE revision=%s", (rev,)).fetchone():
        return False
    events = discover(db, grant)
    must(events[rev - 1] == event, "changed dependency")
    facts = catalog(db, grant, event)
    observations, last, waiting = ledger(db, grant, event, facts)
    if waiting:
        return True
    saved = db.execute(
        "SELECT opened,cap,proof FROM strategies WHERE revision=%s", (rev,)
    ).fetchone()
    rows = read_formats(db, grant, event)
    domain = project(db, grant, event, facts)
    if not saved:
        start, cap = now, allowance(db, grant, rev)
        proof = plan(grant, event, facts, domain, start, cap)
        db.execute("INSERT INTO strategies VALUES(%s,%s,%s,%s)", (rev, start, cap, Jsonb(proof)))
    else:
        start, cap, proof = saved
        must(cap <= allowance(db, grant, rev), "changed authority")
    node, clock = certify(grant, event, facts, rows, start, cap, proof, observations)
    must(clock == now, "interrupted time window")
    if node:
        live(db, grant, ["lookup", "retain"])
        key = node[0]
        q = {
            "event": sha(event),
            "grant": sha(grant),
            "previous": last,
            "key": key,
            "source": sha(facts[key]),
            "plan": sha(proof),
            "at": clock,
        }
        db.execute("INSERT INTO inquiries VALUES(%s,%s,%s)", (rev, len(observations) + 1, Jsonb(q)))
        return True
    result, basis = report(grant, event, facts, domain, {o["key"]: o["bit"] for o in observations})
    certify(grant, event, facts, rows, start, cap, proof, observations, (result, basis))
    spent = sum(o["cost"] for o in observations)
    basis.update(
        proof=sha(proof),
        receipts=last,
        spent=spent,
        limits=reason(
            facts, grant, basis["missing"], clock, cap - spent, event["at"] + grant["sla"]
        ),
    )
    rights = ["publish"]
    if rev < len(events) or now > event["at"] + grant["sla"]:
        rights.append("recover")
    if event["withdraws"]:
        rights.append("withdraw")
    if not grant["pinned"]:
        rights.extend(["pause", "resume"])
    live(db, grant, rights)
    db.execute(
        "INSERT INTO requests VALUES(%s,%s,%s,%s,%s,%s)",
        (rev, sha(event), Jsonb(result), Jsonb(basis), now, sha(grant)),
    )
    db.execute("DELETE FROM gaps WHERE revision=%s", (rev,))
    return False


def inspect(db: DB, grant: Json, events: list[Json], action: str) -> Json:
    observed = verify(db, grant, events)
    now = live(db, grant, ["audit", "retain"])
    must(now <= grant["audit_until"], "retention limit")
    missing, late, details, required = [], [], [], []
    total = 0
    assessments = []
    for event in events:
        rev = event["rev"]
        facts = catalog(db, grant, event)
        observations, last, waiting = ledger(db, grant, event, facts)
        purchase = sum(r["cost"] for r in observations)
        total += purchase
        record = db.execute(
            "SELECT opened,cap,proof,result,basis,source,submitted,mandate "
            "FROM strategies LEFT JOIN requests USING(revision) WHERE revision=%s",
            (rev,),
        ).fetchone()
        result = None
        info = {
            "revision": rev,
            "at": event["at"],
            "due": event["due"],
            "reads": len(observations),
            "spent": purchase,
            "waiting": waiting,
            "facts": list(facts),
        }
        if record:
            start, cap, proof, result, basis, source, submitted, mandate = record
            must(purchase <= cap <= grant["investigation"]["caps"][rev - 1], "overdraw")
            rows = read_formats(db, grant, event)
            node, clock = certify(
                grant,
                event,
                facts,
                rows,
                start,
                cap,
                proof,
                observations,
                (result, basis) if result else None,
            )
            if result:
                must(
                    not waiting
                    and source == sha(event)
                    and submitted == clock
                    and mandate == sha(grant)
                    and basis["proof"] == sha(proof)
                    and basis["receipts"] == last
                    and basis["spent"] == purchase,
                    "unbound publication",
                )
            info.update(
                next=node[0] if node else None,
                guarantee=proof["guarantee"],
                result=result,
                smallest_outstanding=basis["missing"] if basis else [],
                limitations=basis["limits"] if basis else [],
            )
            if action == "verify":
                info["certificate"] = proof
            if action in ("explain", "verify", "impact"):
                info.update(basis=basis, prior=event["prior"], observations=observations)
        if action == "discover":
            info.update(registers=facts, dependencies=event["rules"])
        details.append(info)
        for reader in ("archive", "decision", "dashboard"):
            deadline = event["at"] + grant["sla"]
            receipt = observed.get((rev, reader))
            if (
                reader == "dashboard"
                and rev < len(events)
                and not receipt
                and events[rev]["at"] <= deadline
            ):
                continue
            key = [rev, reader]
            required.append([*key, deadline, receipt and receipt["observed"]])
            if reader == "decision":
                for decision, due in event["due"].items():
                    seen = receipt["observed"] if receipt else None
                    state = result["impact"][decision] if result and receipt else "missing"
                    assessments.append(
                        {
                            "revision": rev,
                            "id": decision,
                            "due": due,
                            "state": state,
                            "observed": seen,
                            "overdue": (seen if receipt else now) > due,
                        }
                    )
            if not receipt:
                missing.append(key)
            else:
                must(
                    result and receipt["source"] == sha(event) and receipt["value"] == sha(result),
                    "wrong historical result",
                )
                if receipt["observed"] > deadline:
                    late.append(key)
    policy = grant["investigation"]
    must(total <= policy["budget"], "cumulative evidence overdraw")
    if events and (len(events), "dashboard") in observed:
        must(
            db.execute("SELECT revision,payload FROM dashboard").fetchone()
            == (len(events), details[-1]["result"]),
            "stale dashboard",
        )
    return {
        "coverage": "incomplete" if missing else "complete",
        "required": required,
        "missing": missing,
        "late": late,
        "assessments": assessments,
        "spent": total,
        "details": details,
        "at": now,
        "holds": db.execute("SELECT revision,reason FROM gaps").fetchall(),
    }


def operate(
    root: Path, action: str, once: bool = False, adapters: Plans | None = None
) -> Iterator[Json]:
    if adapters is None:
        from .planner import conclude, enumerate_allocations, solve

        def project(db: DB, grant: Json, event: Json, facts: Catalog) -> Worlds:
            return enumerate_allocations(grant, event, read_formats(db, grant, event), facts)

        adapters = project, solve, conclude
    with connection(root) as db:
        grant = authority(db)
        must(
            grant.get("investigation") and grant["installation"].startswith("inquiry"),
            "investigation grant",
        )
        if action == "activate":
            with db.transaction():
                fence(db, grant, 0, "activate")
                must(not discover(db, grant), "activate before first publication")
                db.execute("INSERT INTO activated VALUES(true,%s)", (sha(grant),))
            yield {"activated": sha(grant)}
            return
        must(
            db.execute("SELECT digest FROM activated").fetchone() == (sha(grant),), "grant changed"
        )
        while True:
            try:
                with db.transaction():
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    events = discover(db, grant)
                    if action != "follow":
                        yield inspect(db, grant, events, action)
                        return
                    pending = {r[0] for r in db.execute("SELECT revision FROM requests")}
                for event in reversed(events):
                    rev = event["rev"]
                    if rev in pending:
                        continue
                    try:
                        with db.transaction():
                            if advance(db, grant, event, adapters):
                                break
                    except (ValueError, KeyError, TimeoutError, InvalidSignature) as exc:
                        db.execute(
                            "INSERT INTO gaps VALUES(%s,%s) ON CONFLICT(revision) "
                            "DO UPDATE SET reason=excluded.reason",
                            (rev, str(exc) or "unknown"),
                        )
            except (ValueError, KeyError, InvalidSignature) as exc:
                if action != "follow" or once:
                    yield {"coverage": "unknown", "reason": str(exc) or "untrusted evidence"}
                    return
            if once:
                yield {"swept": True}
                return
            time.sleep(0.05)
