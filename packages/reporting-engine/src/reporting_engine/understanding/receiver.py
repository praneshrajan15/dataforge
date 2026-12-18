"""Append-only, offline v2 recipient. The proposer has no database credentials."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Collection
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb

from ..ports import Database, connect, digest, read, require, required, sign, wire
from ..service_media import observe, render
from . import registers
from .admission import certify
from .evidence import lineage
from .grids import intake


def seal(value: dict[str, Any]) -> dict[str, Any]:
    return sign(Ed25519PrivateKey.from_private_bytes(Path("key").read_bytes()), value)


def dependencies(
    papers: list[dict[str, Any]], party: str, month: int, issuers: Collection[str]
) -> list[dict[str, Any]]:
    """Conservatively reopen prior editions touched by a new instrument."""
    selected = {}
    for d in papers:
        line = d["text"]
        if d["issuer"] not in issuers:
            continue
        finding = re.fullmatch(r"Finding under (\w+): .+", line)
        if finding and finding[1] not in selected:
            continue
        if (
            line.startswith("Withdraw ")
            and line.endswith(".")
            and line[9:-1] not in selected
            and any(p["id"] == line[9:-1] for p in papers)
        ):
            continue
        m = re.fullmatch(r"(?:Policy|Precedent) for (\w+) from (\d+): .+", line)
        scope = re.match(r"^(?:Policy|Precedent) for (\w+)(?: |:)", line)
        if scope and party != scope[1]:
            continue
        if m and (party != m[1] or int(m[2]) > month):
            continue
        w = re.fullmatch(r"Waiver \w+ (\d+) for (\w+): .+", line)
        if w and (party != w[2] or int(w[1]) != month):
            continue
        selected[d["id"]] = d
    return list(selected.values())


def inventory(
    db: Database, grant: dict[str, Any], pin: str, now: int
) -> tuple[
    int,
    str,
    dict[int, tuple[int, dict[str, Any], dict[str, Any]]],
    list[dict[str, Any]],
    dict[int, dict[str, Any]],
]:
    head, papers, sources, ids = "", [], {}, set()
    directories = {}
    rev = sum(t <= now for t in grant["calendar"])
    require(rev > 0, "before first publication")
    rows = db.execute("SELECT rev,packet,files FROM publications ORDER BY rev").fetchall()
    require(len(rows) == rev, "incomplete calendar")
    for expected, (n, page, files) in enumerate(rows, 1):
        item = read(page, grant["publisher"])
        require(
            n == expected == item["rev"]
            and item["at"] == grant["calendar"][n - 1]
            and item["grant"] == pin
            and item["previous"] == head
            and item["files"] == digest(files)
            and item["complete"] is True,
            "changed publication",
        )
        if "registers" in grant:
            require(grant.get("objective") == "protected-v1", "missing investigation mandate")
            directories[item["at"]] = registers.verify_directory(item, grant)
        for paper in item["instruments"]:
            require(paper["id"] not in ids and paper["at"] == item["at"], "unsealed instrument")
            ids.add(paper["id"])
            papers.append(paper)
        month = item["period"]
        if month is not None:
            require(month in grant["periods"] and month not in sources, "unscoped period")
            sources[month] = n, item, files
        head = digest(page)
    if grant["start"] == "catalog":
        (pointer,) = required(
            db.execute("SELECT pointer FROM catalog WHERE id='offline'").fetchone()
        )
        require(read(pointer, grant["publisher"]) == {"head": head, "grant": pin}, "stale catalog")
    else:
        require(grant["start"] == "supplied", "unsupported path")
    return rev, head, sources, papers, directories


def archive(
    db: Database, grant: dict[str, Any], pin: str
) -> tuple[
    dict[str, Any], dict[str, Any], dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]
]:
    latest: dict[str, Any] = {}
    cache: dict[str, Any] = {}
    history: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = {}
    for task, ticket, proof, files in db.execute(
        "SELECT * FROM archive ORDER BY (ticket->'body'->>'rev')::int,task"
    ):
        t = read(ticket, grant["recipient"])
        previous = latest.get(t["key"], {})
        require(
            t["grant"] == pin
            and t["task"] == task
            and t["previous"] == digest(previous)
            and t["proof"] == digest(proof)
            and t["files"] == digest(files),
            "broken edition chain",
        )
        latest[t["key"]] = ticket
        history[task] = (ticket, proof, files)
        if grant["retain"] and len(proof["rule"]["masks"]) == 1:
            cache[proof["learning"]["key"]] = proof["rule"]
    require(len(wire(cache)) <= grant["storage"], "learning storage exceeded")
    return latest, cache, history


def arrivals(x: dict[str, Any], offer: dict[str, Any]) -> int:
    arrival: int = x["now"] + offer["delay"]
    require(
        offer["purpose"] == "report"
        and offer["id"] not in x["answers"]
        and 0 < offer["cost"] <= x["budget"]
        and x["now"] < arrival < offer["until"]
        and arrival <= x["horizon"],
        "unauthorized read",
    )
    return arrival


def snapshot(
    db: Database,
    grant: dict[str, Any],
    sources: dict[int, tuple[int, dict[str, Any], dict[str, Any]]],
    papers: list[dict[str, Any]],
    now: int,
    party: str,
    month: int,
    task: str,
    directories: dict[int, dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    n, item, files = sources[month]
    tables = intake(db, n, files, grant["formats"])
    raw = dict(item["materials"], tables=tables)
    require(digest(raw) == item["raw"], "stale materials")
    decision, due, horizon = grant["limits"]
    # An export may quote the governing body. Only the instrument stream can speak for it.
    require(set(raw) == {"end", "papers", "tables", "prior", "menu"}, "unexpected source field")
    governing = {name for names in grant["powers"].values() for name in names}
    correspondence = [p for p in raw["papers"] if p["issuer"] not in governing]
    x = dict(
        raw,
        recipient=party,
        period=month,
        asof=now,
        powers=grant["powers"],
        registrar=grant["registrar"],
        papers=correspondence + papers,
        prior=raw["prior"],
        budget=grant["budget"],
        answers={},
        now=0,
        decision_due=decision,
        due=due,
        horizon=horizon,
    )
    if len(correspondence) != len(raw["papers"]):
        x["unverified"] = [p for p in raw["papers"] if p["issuer"] in governing]
    if "objective" in grant:
        require(
            grant["objective"] == "protected-v1"
            and grant["budget"] == 2
            and decision == 2
            and due >= decision
            and horizon >= decision,
            "unknown investigation grant",
        )
        x["objective"] = grant["objective"]
    offers = {o["id"]: o for o in x["menu"]}
    require(len(offers) == len(x["menu"]), "ambiguous offer")
    allowed = {}
    if directories:
        entries = registers.scope(directories[now], party, month)
        allowed = registers.prepare(x, entries, item["raw"])
    for seq, packet in db.execute(
        "SELECT seq,packet FROM answers WHERE task=%s ORDER BY seq", (task,)
    ):
        a = read(packet, grant["broker"])
        require(
            seq == len(x["answers"]) + len(x.get("acquired", {}))
            and a["before"] == digest(x)
            and a["task"] == task
            and a["db"] == grant["db"],
            "invalid reply",
        )
        if a["id"] in allowed:
            registers.apply(x, a["id"], a["reply"], allowed)
            continue
        offer = offers[a["id"]]
        require(a["reply"] in ("yes", "no", "unknown"), "invalid reply")
        x["now"] = arrivals(x, offer)
        x["budget"] -= offer["cost"]
        x["answers"][a["id"]] = a["reply"]
    return x, offers, allowed


def observe_once(
    db: Database,
    grant: dict[str, Any],
    task: str,
    history: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    ticket, proof, files = history[task]
    actual = observe(files, grant["formats"])
    if "sql" in grant["formats"]:
        rows: dict[str, Any] = dict(
            db.execute("SELECT metric,possible FROM reader WHERE task=%s", (task,)).fetchall()
        )
        require(rows == actual, "physical reader changed")
    require(wire(actual) == wire(proof["claims"]), "reader mismatch")
    receipt = {
        "task": task,
        "ticket": digest(ticket),
        "formats": grant["formats"],
        "claims": actual,
    }
    saved = db.execute("SELECT ticket FROM observed WHERE task=%s", (task,)).fetchone()
    if saved:
        require(read(saved[0], grant["observer"]) == receipt, "receipt changed")
        if not isinstance(saved[0], dict):
            raise ValueError("invalid ticket")
        return saved[0]
    packet = seal(receipt)
    db.execute("INSERT INTO observed VALUES(%s,%s)", (task, Jsonb(packet)))
    return packet


def transact(db: Database, request: dict[str, Any]) -> dict[str, Any] | list[str]:
    action = request["action"]
    db.execute("SELECT pg_advisory_xact_lock(6801)")
    owner, authority, pin = required(db.execute("TABLE mandate").fetchone())
    grant = read(authority, owner)
    now, revoked, edit = required(db.execute("TABLE ticks").fetchone())
    require(
        grant["purpose"] == "report-v2"
        and grant["db"] == db.info.dbname
        and grant["owner"] == owner
        and not revoked
        and now < grant["until"]
        and action in grant["rights"],
        "outside grant",
    )
    if action == "activate":
        require(not pin and now < min(grant["calendar"]), "already active")
        db.execute("UPDATE mandate SET pin=%s", (digest(authority),))
        return {"active": True}
    require(pin == digest(authority), "mandate changed")
    rev, head, sources, papers, directories = inventory(db, grant, pin, now)
    latest, cache, history = archive(db, grant, pin)
    task = request.get("task")
    if action == "observe":
        if not isinstance(task, str):
            raise ValueError("missing task identifier")
        return observe_once(db, grant, task, history)
    if action == "review":
        reports = []
        memory: dict[str, Any] = {}
        for label, (ticket, proof, _files) in history.items():
            t = ticket["body"]
            party, period = t["key"].split("/")
            at = grant["calendar"][t["rev"] - 1]
            applicable = [p for p in papers if p["at"] <= at]
            x, _, _ = snapshot(
                db, grant, sources, applicable, at, party, int(period), label, directories
            )
            missing: dict[str, Any] = {}
            witnesses = certify(x, proof, memory, explain=True, records=missing)
            if directories:
                missing["registers"] = x["acquired"]
                missing["bindings"] = x["bindings"]
            if grant["retain"] and len(proof["rule"]["masks"]) == 1:
                memory[proof["learning"]["key"]] = proof["rule"]
            observed = db.execute("SELECT ticket FROM observed WHERE task=%s", (label,)).fetchone()
            if observed:
                require(
                    read(observed[0], grant["observer"])
                    == {
                        "task": label,
                        "ticket": digest(ticket),
                        "formats": grant["formats"],
                        "claims": proof["claims"],
                    },
                    "stale witness",
                )
            reports.append(
                [
                    ticket,
                    proof,
                    {
                        "witnesses": witnesses,
                        "missing": missing,
                        "history": lineage(x),
                        "observed": bool(observed),
                        "terms": [d for d in x["papers"] if d["id"] in proof["rule"]["citations"]],
                    },
                ]
            )
        return {"editions": reports, "papers": papers}
    pending = {}
    for month, (_n, item, _) in sources.items():
        for party, issuers in grant["powers"].items():
            key = f"{party}/{month}"
            relevant = dependencies(papers, party, month, issuers)
            basis = digest([item["raw"], relevant])
            if directories:
                entries = registers.scope(directories[now], party, month)
                active = sorted(
                    k
                    for k, d in entries.items()
                    if d["issued"] <= now < d["expires"] - grant["limits"][0]
                )
                basis = digest([basis, entries, active])
            previous = latest.get(key, {})
            if not previous or previous["body"]["basis"] != basis:
                pending[f"{key}/{rev}"] = party, month, basis, previous
    if action == "pending":
        return sorted(pending)
    if not isinstance(task, str) or task not in pending:
        raise ValueError("duplicate or no obligation")
    party, month, basis, previous = pending[task]
    x, offers, allowed = snapshot(db, grant, sources, papers, now, party, month, task, directories)
    context = {
        "head": head,
        "db": grant["db"],
        "task": task,
        "previous": digest(previous),
        "evidence": digest(x),
        "cache": digest(cache),
        "edit": edit,
    }
    if action == "snapshot":
        return {"context": context, "input": x, "memory": cache}
    require(request["context"] == context and not edit, "stale proposal or protected edit")
    if action == "ask":
        name = request["id"]
        before = digest(x)
        seq = len(x["answers"]) + len(x.get("acquired", {}))
        if name in allowed:
            require(
                name not in x["acquired"]
                and x["budget"] > 0
                and x["now"] < x["decision_due"]
                and now + x["now"] + 1 < grant["until"],
                "unauthorized register read",
            )
        else:
            offer = offers[name]
            end = arrivals(x, offer)
            require(
                now + end < grant["until"]
                and ("objective" not in grant or end <= x["decision_due"]),
                "late evidence",
            )
        (reply,) = required(
            db.execute("SELECT reply FROM vault WHERE task=%s AND id=%s", (task, name)).fetchone()
        )
        if name in allowed:
            reply = json.loads(reply)
            registers.apply(x, name, reply, allowed)
        packet = seal(
            {"task": task, "id": name, "reply": reply, "before": before, "db": grant["db"]}
        )
        db.execute("INSERT INTO answers VALUES(%s,%s,%s)", (task, seq, Jsonb(packet)))
        return packet
    effect = "correct" if previous else "issue"
    require(
        action == "publish"
        and effect in grant["actions"][party]
        and month in grant["periods"]
        and x["now"] <= x["horizon"]
        and now + x["now"] < grant["until"],
        "no delivery right",
    )
    proof = request["proof"]
    certify(x, proof, cache)
    if grant["retain"] and len(proof["rule"]["masks"]) == 1:
        cache[proof["learning"]["key"]] = proof["rule"]
        require(len(wire(cache)) <= grant["storage"], "learning storage exceeded")
    files = render(proof["claims"], grant["formats"])
    require(observe(files, grant["formats"]) == proof["claims"], "invalid rendering")
    ticket = seal(
        {
            "task": task,
            "key": f"{party}/{month}",
            "rev": rev,
            "action": effect,
            "basis": basis,
            "grant": pin,
            "previous": digest(previous),
            "proof": digest(proof),
            "files": digest(files),
            "head": head,
            "at": now + x["now"],
            "evidence": proof["evidence"],
        }
    )
    db.execute(
        "INSERT INTO archive VALUES(%s,%s,%s,%s)", (task, Jsonb(ticket), Jsonb(proof), Jsonb(files))
    )
    if "sql" in grant["formats"]:
        for k, v in proof["claims"].items():
            db.execute("INSERT INTO reader VALUES(%s,%s,%s)", (task, k, Jsonb(v)))
    return ticket


def operate(path: str | Path, request: dict[str, Any]) -> dict[str, Any] | list[str]:
    try:
        with connect(path) as db, db.transaction():
            return transact(db, request)
    except (
        InvalidSignature,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        AttributeError,
        OverflowError,
    ) as error:
        return {"refused": str(error) or "invalid signature"}


if __name__ == "__main__":
    print(json.dumps(operate(sys.argv[1], json.load(sys.stdin))))
