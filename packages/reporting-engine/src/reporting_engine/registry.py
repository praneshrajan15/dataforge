"""Signed service registry for offline installations. Invoked under separate peer accounts."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb

from .certify import certify
from .ports import Database, connect, digest, read, require, required, sign, wire
from .service_media import intake, observe, render


def _offer(x: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [o for o in x["menu"] if o["id"] == name]
    require(len(matches) == 1 and name not in x["answers"], "unknown or repeated read")
    o = matches[0]
    require(
        o["purpose"] == "report"
        and 0 < o["cost"] <= x["budget"]
        and o["delay"] > 0
        and x["now"] + o["delay"] < o["until"]
        and x["now"] + o["delay"] <= x["horizon"],
        "unavailable evidence",
    )
    if not isinstance(o, dict):
        raise ValueError("invalid offer")
    return o


def _apply(x: dict[str, Any], o: dict[str, Any], answer: str) -> None:
    require(answer in ("yes", "no") or (o.get("uncertain") and answer == "unknown"), "bad answer")
    x["answers"][o["id"]] = answer
    x["budget"] -= o["cost"]
    x["now"] += o["delay"]


def _current(
    db: Database, action: str, rev: int
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    db.execute("SELECT pg_advisory_xact_lock(6801)")
    owner, packet, pin = required(db.execute("TABLE mandate").fetchone())
    grant = read(packet, owner)
    t, revoked, edit = required(db.execute("TABLE ticks").fetchone())
    require(
        grant["db"] == db.info.dbname
        and grant["purpose"] == "service-v1"
        and action in grant["rights"]
        and not revoked
        and 0 <= t < grant["until"],
        "authority unavailable",
    )
    if action == "activate":
        require(pin is None and t < grant["calendar"][0], "already active or late")
        db.execute("UPDATE mandate SET pin=%s", (digest(packet),))
        return grant, {}, {}
    require(pin == digest(packet), "changed mandate")
    chain: list[dict[str, Any]] = []
    if grant["start"] == "catalog":
        (pointer,) = required(
            db.execute("SELECT pointer FROM catalog WHERE id=%s", (grant["root"],)).fetchone()
        )
        pointer = read(pointer, grant["publisher"])
        require(pointer["root"] == grant["root"] and pointer["grant"] == pin, "bad catalog")
    elif grant["start"] != "supplied":
        raise ValueError("unsupported distribution")
    head = 0
    previous = ""
    for number, page in db.execute("SELECT rev,packet FROM publications ORDER BY rev"):
        doc = read(page, grant["publisher"])
        require(
            doc["grant"] == pin
            and doc["rev"] == number == len(chain) + 1
            and doc["at"] == grant["calendar"][number - 1]
            and doc["previous"] == previous
            and doc["scope"] == "complete-period",
            "changed lineage",
        )
        if not doc["withheld"]:
            head = number
        chain.append(doc)
        previous = digest(page)
    require(len(chain) == sum(at <= t for at in grant["calendar"]), "missing edition")
    if grant["start"] == "catalog":
        require(pointer["head"] == previous, "stale catalog")
    require(1 <= rev <= len(chain) and not chain[rev - 1]["withheld"], "no publication")
    doc = chain[rev - 1]
    require(edit != rev and t < doc["retain"], "protected or expired")
    (files,) = required(
        db.execute("SELECT files FROM publications WHERE rev=%s", (rev,)).fetchone()
    )
    require(digest(files) == doc["files"], "modified input")
    x = intake(files, grant["formats"])
    require(
        digest(x) == doc["data"]
        and x["live"]["end"] == doc["period"]
        and x["budget"] <= grant["budget"]
        and not x["answers"]
        and [x[k] for k in ("decision_due", "due", "horizon")] == grant["limits"],
        "unapproved report contract",
    )
    history: list[dict[str, Any]] = []
    x["now"] = t - doc["at"]
    for (answer,) in db.execute("SELECT packet FROM answers WHERE rev=%s ORDER BY seq", (rev,)):
        item = read(answer, grant["broker"])
        require(
            item["edition"] == digest(doc) and item["before"] == digest(history), "unbound response"
        )
        o = _offer(dict(x, now=item["at"]), item["id"])
        require(item["at"] + o["delay"] <= t - doc["at"], "early observation")
        history.append(answer)
        _apply(x, o, item["reply"])
        x["now"] = t - doc["at"]
    require(0 <= x["now"] <= x["horizon"], "outside recovery window")
    context = {
        "grant": pin,
        "edition": digest(doc),
        "reads": digest(history),
        "snapshot": digest(x),
        "rev": rev,
        "head": head,
        "at": t,
        "publication": doc["at"],
        "sequence": len(history),
    }
    return grant, context, x


def _receive(
    db: Database,
    grant: dict[str, Any],
    ctx: dict[str, Any],
    x: dict[str, Any],
    proof: dict[str, Any],
    key: Ed25519PrivateKey,
) -> dict[str, Any]:
    rev = ctx["rev"]
    certify(x, proof)
    require("hold" not in proof, "no release")
    prior = db.execute("SELECT ticket FROM archive WHERE rev=%s", (rev,)).fetchone()
    if prior:
        require(read(prior[0], grant["recipient"])["proof"] == digest(proof), "conflicting retry")
        if not isinstance(prior[0], dict):
            raise ValueError("invalid ticket")
        return prior[0]
    values = proof["claims"]
    files = render(values, grant["formats"])
    require(wire(observe(files, grant["formats"])) == wire(values), "stale rendering")
    readers = ["archive", "decision"]
    if ctx["head"] == rev:
        readers.append("dashboard")
        require(
            db.execute(
                "INSERT INTO dashboard VALUES(true,%s,%s) ON CONFLICT(id) DO UPDATE "
                "SET rev=excluded.rev,value=excluded.value WHERE dashboard.rev<excluded.rev",
                (rev, Jsonb(values)),
            ).rowcount
            == 1,
            "head regression",
        )
    ticket = sign(
        key, {"context": ctx, "readers": readers, "files": digest(files), "proof": digest(proof)}
    )
    db.execute(
        "INSERT INTO archive VALUES(%s,%s,%s,%s)", (rev, Jsonb(ticket), Jsonb(proof), Jsonb(files))
    )
    for metric, options in values.items():
        db.execute("INSERT INTO facts VALUES(%s,%s,%s)", (rev, metric, Jsonb(options)))
        if metric.startswith("prior"):
            db.execute("INSERT INTO decisions VALUES(%s,%s,%s)", (rev, metric[5:], Jsonb(options)))
    return ticket


def _witness(
    db: Database,
    grant: dict[str, Any],
    ctx: dict[str, Any],
    x: dict[str, Any],
    key: Ed25519PrivateKey,
) -> dict[str, Any]:
    rev = ctx["rev"]
    ticket, proof, files = required(
        db.execute("SELECT ticket,proof,files FROM archive WHERE rev=%s", (rev,)).fetchone()
    )
    body = read(ticket, grant["recipient"])
    require(
        digest(files) == body["files"]
        and digest(proof) == body["proof"]
        and ctx == body["context"],
        "mixed release",
    )
    certify(x, proof)
    values = observe(files, grant["formats"])
    cells: dict[str, Any] = dict(
        db.execute("SELECT metric,possible FROM facts WHERE rev=%s", (rev,))
    )
    prior: dict[str, Any] = dict(
        db.execute("SELECT name,impact FROM decisions WHERE rev=%s", (rev,))
    )
    require(
        values == cells == proof["claims"]
        and prior == {k: values["prior" + k] for k, *_ in x["prior"]},
        "reader mismatch",
    )
    if "dashboard" in body["readers"]:
        require(
            db.execute("SELECT rev,value FROM dashboard").fetchone() == (rev, values),
            "stale dashboard",
        )
    observation = sign(
        key, {"ticket": digest(ticket), "claims": values, "prior": prior, "at": ctx["at"]}
    )
    db.execute("INSERT INTO observed VALUES(%s,%s)", (rev, Jsonb(observation)))
    return observation


def operate(db: Database, request: dict[str, Any], key: Ed25519PrivateKey) -> dict[str, Any]:
    """Authenticate against the current catalog and serialize each effect with its checks."""
    action, rev = request["action"], request["rev"]
    grant, ctx, x = _current(db, action, rev)
    if action == "activate":
        return {"active": True}
    if action == "snapshot":
        return {"context": ctx, "input": x}
    require(ctx == request["context"], "stale basis")
    if action == "ask":
        o = _offer(x, request["id"])
        require(
            ctx["at"] + o["delay"] < grant["until"]
            and not db.execute("SELECT 1 FROM archive WHERE rev=%s", (rev,)).fetchone(),
            "closed inquiry",
        )
        (reply,) = required(
            db.execute("SELECT reply FROM vault WHERE rev=%s AND id=%s", (rev, o["id"])).fetchone()
        )
        packet = sign(
            key,
            {
                "edition": ctx["edition"],
                "before": ctx["reads"],
                "at": x["now"],
                "id": o["id"],
                "reply": reply,
            },
        )
        db.execute("INSERT INTO answers VALUES(%s,%s,%s)", (rev, ctx["sequence"], Jsonb(packet)))
        db.execute("UPDATE ticks SET t=t+%s", (o["delay"],))
        return packet
    if action == "publish":
        return _receive(db, grant, ctx, x, request["proof"], key)
    require(action == "observe", "invalid service")
    return _witness(db, grant, ctx, x, key)


def main() -> None:
    """One request on a disposable peer-authenticated service connection."""
    key = Ed25519PrivateKey.from_private_bytes(Path("key").read_bytes())
    with connect(sys.argv[1]) as db:
        try:
            with db.transaction():
                result = operate(db, json.load(sys.stdin), key)
        except ValueError as error:
            result = {"refused": str(error)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
