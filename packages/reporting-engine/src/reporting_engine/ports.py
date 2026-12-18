"""Neutral signed document, observation and receiver protocol. No domain bindings."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
from typing import Any

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from psycopg.types.json import Jsonb

Database = psycopg.Connection[tuple[Any, ...]]
Materials = tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    int,
    int,
    dict[str, str],
]


def required(row: tuple[Any, ...] | None) -> tuple[Any, ...]:
    if row is None:
        raise ValueError("missing required database record")
    return row


HOME = Path("/tmp/report-lab")
ORIGIN = "https://publications.invalid/"


def require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def wire(item: object) -> bytes:
    return json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(item: object) -> str:
    return hashlib.sha256(wire(item)).hexdigest()


def sign(key: Ed25519PrivateKey, item: dict[str, Any]) -> dict[str, Any]:
    return {"body": item, "signature": key.sign(wire(item)).hex()}


def read(packet: dict[str, Any], key: str) -> dict[str, Any]:
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
        bytes.fromhex(packet["signature"]), wire(packet["body"])
    )
    body = packet["body"]
    if not isinstance(body, dict):
        raise ValueError("invalid signed document")
    return body


def connect(workspace: str | Path) -> Database:
    path = Path(workspace)
    require(
        os.environ.get("GITHUB_ACTIONS") == "true"
        and path.resolve() == path
        and path.parent == HOME
        and re.fullmatch(r"demo[a-z0-9]+", path.name),
        "hosted lab only",
    )
    return psycopg.connect(host=str(HOME / "socket"), dbname=path.name, autocommit=True)


def table(db: Database, rev: int, part: str, links: dict[str, Any]) -> list[dict[str, Any]]:
    common = None
    for kind, source in links.items():
        if kind == "sql":
            grid = [
                row[0]
                for row in db.execute(
                    "SELECT cells FROM inputs WHERE rev=%s AND part=%s ORDER BY line", (rev, part)
                )
            ]
            require(digest(grid) == source, "changed input")
        elif kind == "xlsx":
            import openpyxl

            sheet = openpyxl.load_workbook(
                io.BytesIO(base64.b64decode(source, validate=True)),
                read_only=True,
                keep_links=False,
            )
            require(sheet.sheetnames == ["Ledger", "History"], "unsupported workbook")
            cells = list(sheet[part].rows)
            require(all(c.data_type != "f" for line in cells for c in line), "active input")
            grid = [[str(c.value) for c in line] for line in cells]
            sheet.close()
        elif kind == "csv":
            grid = list(csv.reader(io.StringIO(source), strict=True))
        else:
            raise ValueError("unsupported medium")
        names, *data = grid
        require(len(names) == len(set(names)) and 0 < len(data) <= 128, "ambiguous table")
        values = [dict(zip(names, row, strict=True)) for row in data]
        require(common is None or common == values, "linked snapshot mismatch")
        common = values
    if not common:
        raise ValueError("empty material")
    return common


def impact(values: dict[str, Any], prior: list[dict[str, Any]]) -> dict[str, str]:
    out = {}
    for d in prior:
        lo, hi = values[d["key"]]
        cutoff = d["threshold"]
        out[d["id"]] = (
            "uncertain"
            if lo < cutoff <= hi
            else "unchanged"
            if (lo >= cutoff) == d["outcome"]
            else "changed"
        )
    return out


class Installation:
    def __init__(self, workspace: str) -> None:
        self.db = connect(workspace)
        require(self.db.execute("TABLE version").fetchall() == [(1,)], "unsupported lab version")
        owner, packet = required(self.db.execute("SELECT * FROM authority").fetchone())
        self.grant = read(packet, owner)
        self.pin = digest(self.grant)
        require(
            "interpretation" not in self.grant
            or self.grant["interpretation"] == "invoice-closed-v1",
            "unsupported interpretation",
        )
        require(
            self.grant["family"] == "dated invoice adjustments with exemption",
            "new meaning requires owner approval",
        )
        require(
            self.grant["installation"] == self.db.info.dbname
            and self.grant["kind"] == "offline-terms-v1",
            "installation binding",
        )
        self.context: dict[int, str] = {}

    def time(self, *rights: str) -> int:
        now, revoked = required(self.db.execute("SELECT t,revoked FROM clock").fetchone())
        require(
            not revoked
            and self.grant["from"] <= now < self.grant["until"]
            and set(rights) <= set(self.grant["rights"]),
            "authority expired, revoked or insufficient",
        )
        if type(now) is not int:
            raise ValueError("invalid clock")
        return now

    def lock(self) -> None:
        self.db.execute("SELECT pg_advisory_xact_lock(5077)")

    def active(self) -> None:
        current = required(self.db.execute("TABLE authority").fetchone())
        require(digest(read(current[1], current[0])) == self.pin, "mandate changed")
        require(
            self.db.execute("SELECT digest FROM activated").fetchone() == (self.pin,),
            "mandate not activated",
        )

    def activate(self) -> None:
        with self.db.transaction():
            self.lock()
            require(
                self.time("activate") < self.grant["calendar"][0] and not self.events(),
                "activate before publication",
            )
            self.db.execute("INSERT INTO activated VALUES(true,%s)", (self.pin,))

    def page(self, ref: dict[str, Any]) -> dict[str, Any]:
        url = ref["url"]
        require(url.startswith(ORIGIN) and re.fullmatch("[a-z0-9]+", url[len(ORIGIN) :]), "origin")
        row = self.db.execute("SELECT packet FROM pages WHERE url=%s", (url,)).fetchone()
        if row is None:
            raise ValueError("missing document")
        doc = read(row[0], self.grant["publisher"])
        require(
            doc["url"] == url
            and doc["series"] == self.grant["series"]
            and digest(doc) == ref["digest"],
            "replayed material",
        )
        return doc

    def events(self) -> dict[int, dict[str, Any]]:
        now = self.time("read", "retain")
        head = read(
            required(self.db.execute("SELECT head FROM clock").fetchone())[0],
            self.grant["publisher"],
        )
        require(head["url"] == self.grant["root"], "catalog root")
        bundle = self.page(head)
        if bundle["kind"] == "catalog":
            bundle = self.page(bundle["distribution"])
        calendar = self.grant["calendar"]
        require(
            bundle["kind"] == "bundle"
            and len(bundle["history"]) == sum(t <= now for t in calendar),
            "calendar gap",
        )
        previous = ""
        out: dict[int, dict[str, Any]] = {}
        for rev, ref in enumerate(bundle["history"], 1):
            e = self.page(ref)
            require(
                e["rev"] == rev
                and e["at"] == calendar[rev - 1]
                and e["previous"] == previous
                and e["period"] == self.grant["period"],
                "edition chain",
            )
            if e.get("withdraws"):
                require(
                    e["withdraws"] in out and e["withdrawn"] == digest(out[e["withdraws"]]),
                    "invalid withdrawal",
                )
            previous = digest(e)
            out[rev] = e
        return out

    def pending(self) -> list[int]:
        self.active()
        with self.db.transaction():
            self.db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            done = {
                row[0]
                for row in self.db.execute(
                    "SELECT rev FROM attempts UNION SELECT rev FROM blocked UNION "
                    "SELECT rev FROM inquiries LEFT JOIN answers USING(rev,id) WHERE packet IS NULL"
                )
            }
            return [
                r for r, e in reversed(self.events().items()) if not e["withheld"] and r not in done
            ]

    def consumed(self) -> int:
        return int(
            required(
                self.db.execute(
                    "SELECT coalesce(sum((query->>'cost')::integer),0) FROM inquiries"
                ).fetchone()
            )[0]
        )

    def materials(self, rev: int, audit: bool = False) -> Materials:
        e = self.events()[rev]
        require(not e["withheld"], "withheld")
        now = self.time("read", "retain")
        require(now < self.grant["retain"], "retention")
        docs = []
        seen = set()
        for ref in e["fragments"]:
            packet = self.page(ref)
            require(
                packet["period"] == e["period"]
                and packet["rev"] == rev
                and packet["id"] not in seen
                and packet["use"] == "report"
                and packet["published"] <= now < packet["retain"],
                "document scope",
            )
            seen.add(packet["id"])
            if not packet["retired"]:
                docs.append({"id": packet["id"], "text": packet["text"]})
        offers = {o["id"]: o for o in e["menu"]}
        require(len(offers) == len(e["menu"]) and not seen.intersection(offers), "unique documents")
        paid = []
        spent = 0
        for key, q, packet in self.db.execute(
            "SELECT id,query,packet FROM inquiries LEFT JOIN answers USING(rev,id) "
            "WHERE rev=%s ORDER BY (query->>'at')::int",
            (rev,),
        ):
            require(packet is not None, "awaiting acceptance")
            obs = read(packet, self.grant["broker"])
            offer = offers.pop(key)
            require(
                obs["request"] == digest(q)
                and q["edition"] == digest(e)
                and q["grant"] == self.pin
                and q["id"] == key
                and q["cost"] == offer["cost"]
                and obs["at"] == q["at"] + offer["delay"] < offer["until"]
                and offer["purpose"] == "report"
                and obs["at"] <= now,
                "observation provenance",
            )
            docs.append({"id": key, "text": obs["text"]})
            paid.append(digest(packet))
            spent += offer["cost"]
        remaining = self.grant["per_edition"] - spent
        require(remaining >= 0 and self.consumed() <= self.grant["limit"], "budget overrun")
        if audit:
            saved = required(
                self.db.execute("SELECT proposal FROM attempts WHERE rev=%s", (rev,)).fetchone()
            )[0]
            now, remaining = saved["at"], saved["remaining"]
        else:
            remaining = min(remaining, self.grant["limit"] - self.consumed())
        tables = []
        for part in ("Ledger", "History"):
            source = e["sources"][part]
            require(set(source) == set(self.grant["formats"]), "missing source")
            tables.append(table(self.db, rev, part, source))
        args: Materials = (
            tables[0],
            tables[1],
            docs,
            list(offers.values()),
            remaining,
            now,
            self.grant["glossary"],
        )
        self.context[rev] = digest([e, paid, args])
        return args

    def fresh(self, rev: int) -> Materials:
        self.lock()
        self.active()
        require(
            not self.db.execute("SELECT 1 FROM blocked WHERE rev=%s", (rev,)).fetchone(),
            "operator hold",
        )
        require(
            not self.db.execute("SELECT 1 FROM attempts WHERE rev=%s", (rev,)).fetchone(),
            "already staged",
        )
        original = self.context.get(rev)
        args = self.materials(rev)
        require(original == self.context[rev], "changed evidence")
        return args

    def request(self, rev: int, key: str) -> None:
        with self.db.transaction():
            _, _, _, offers, remaining, now, _ = self.fresh(rev)
            self.time("lookup")
            valid = [
                f
                for f in offers
                if f["id"] == key
                and f["purpose"] == "report"
                and 0 < f["cost"] <= remaining
                and f["delay"] > 0
                and now + f["delay"] < min(f["until"], self.grant["until"])
            ]
            require(len(valid) == 1, "unapproved read")
            q = {
                "at": now,
                "edition": digest(self.events()[rev]),
                "grant": self.pin,
                "id": key,
                "cost": valid[0]["cost"],
            }
            self.db.execute(
                "INSERT INTO inquiries VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                (rev, key, Jsonb(q)),
            )

    def submit(self, rev: int, decision: dict[str, Any]) -> None:
        with self.db.transaction():
            rows, history, docs, _, remaining, now, _ = self.fresh(rev)
            events = self.events()
            e = events[rev]
            self.time("calculate", "publish")
            if e.get("withdraws"):
                self.time("withdraw")
            if rev < max(events) or now > e["at"] + self.grant["sla"]:
                self.time("recover")
            require(
                set(decision["citations"]) <= {d["id"] for d in docs}
                and decision["rules"]
                and decision["proof"],
                "missing basis",
            )
            if "interpretation" in self.grant:
                from .admission import admit

                admit(self.grant, decision, rows, history, docs)
            proposal = {
                "grant": self.pin,
                "at": now,
                "remaining": remaining,
                "edition": digest(e),
                "evidence": self.context[rev],
                "decision": decision,
                "previous": e["previous"],
            }
            self.db.execute("INSERT INTO attempts VALUES(%s,%s)", (rev, Jsonb(proposal)))
            self.db.execute("DELETE FROM gaps WHERE rev=%s", (rev,))

    def hold(self, rev: int, reason: str) -> None:
        self.db.execute(
            "INSERT INTO gaps SELECT %s,%s WHERE NOT EXISTS "
            "(SELECT 1 FROM attempts WHERE rev=%s) ON CONFLICT(rev) "
            "DO UPDATE SET reason=excluded.reason",
            (rev, reason, rev),
        )

    def proposals(self) -> list[tuple[Any, ...]]:
        return self.db.execute("SELECT rev,proposal FROM attempts ORDER BY rev").fetchall()

    def reconcile(self) -> None:
        self.active()
        self.time("audit")
        rows = self.db.execute(
            "SELECT rev,reader,r.packet,w.packet FROM receipts r JOIN witnessed w "
            "USING(rev,reader) LEFT JOIN reconciled x USING(rev,reader) "
            "WHERE x.rev IS NULL ORDER BY seq"
        ).fetchall()
        for rev, reader, ticket, proof in rows:
            self.validate_receipt(rev, reader, ticket, proof)
            self.db.execute(
                "INSERT INTO reconciled VALUES(%s,%s) ON CONFLICT DO NOTHING", (rev, reader)
            )

    def validate_receipt(
        self, rev: int, reader: str, ticket: dict[str, Any], proof: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        r = read(ticket, self.grant["receiver"])
        w = read(proof, self.grant["observer"])
        require(
            (rev, reader, self.pin) == (r["rev"], r["reader"], r["grant"])
            and w["ticket"] == digest(ticket)
            and w["value"] == r["value"]
            and w["at"] >= r["at"],
            "reader mismatch",
        )
        return r, w

    def status(self, action: str = "status") -> dict[str, Any]:
        with self.db.transaction():
            self.db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            self.active()
            now = self.time("audit")
            events = self.events()
            records = dict(self.proposals())
            observed = {}
            last = ""
            for rev, reader, ticket, proof in self.db.execute(
                "SELECT rev,reader,r.packet,w.packet FROM receipts r LEFT JOIN witnessed w "
                "USING(rev,reader) ORDER BY seq"
            ):
                r = read(ticket, self.grant["receiver"])
                require(
                    r["previous"] == last
                    and rev in records
                    and rev in events
                    and r["proposal"] == digest(records[rev]),
                    "receipt chain",
                )
                last = digest(ticket)
                if proof:
                    _, w = self.validate_receipt(rev, reader, ticket, proof)
                    observed[rev, reader] = w["at"]
            missing, late, required, details = [], [], [], []
            for rev, e in events.items():
                if e["withheld"]:
                    continue
                due = e["at"] + self.grant["sla"]
                readers = ["archive", "decision"]
                if (
                    rev == len(events)
                    or (rev, "dashboard") in observed
                    or events[rev + 1]["at"] > due
                ):
                    readers.append("dashboard")
                for reader in readers:
                    at = observed.get((rev, reader))
                    required.append([rev, reader, due, at])
                    if at is None:
                        missing.append([rev, reader])
                    elif at > due:
                        late.append([rev, reader])
                if action == "discover":
                    details.append([rev, e["fragments"], e["menu"]])
                if rev not in records:
                    continue
                p = records[rev]
                d = p["decision"]
                if action == "verify":
                    self.materials(rev, audit=True)
                    require(
                        p["evidence"] == self.context[rev]
                        and p["grant"] == self.pin
                        and p["edition"] == digest(e),
                        "changed dependencies",
                    )
                    verify_stored(self.db, rev, p, e, observed)
                if action == "impact":
                    details.append([rev, impact(d["values"], e["prior"])])
                elif action != "discover":
                    details.append([rev, d if action == "explain" else d["missing"]])
            return {
                "coverage": "incomplete" if missing else "complete",
                "at": now,
                "required": required,
                "missing": missing,
                "late": late,
                "details": details,
                "spent": self.consumed(),
                "holds": self.db.execute(
                    "SELECT * FROM gaps UNION SELECT * FROM blocked"
                ).fetchall(),
            }


def verify_stored(
    db: Database,
    rev: int,
    p: dict[str, Any],
    e: dict[str, Any],
    observed: dict[tuple[int, str], int],
) -> None:
    if (rev, "archive") not in observed:
        return
    value, files = required(
        db.execute("SELECT payload,files FROM editions WHERE rev=%s", (rev,)).fetchone()
    )
    require(value == p["decision"]["values"], "changed archive")
    cells = db.execute("SELECT name,lo,hi FROM cells WHERE rev=%s", (rev,)).fetchall()
    require({k: [a, b] for k, a, b in cells} == value, "changed SQL reader")
    from .services import inspect

    inspect(files, value)
    for (ticket,) in db.execute("SELECT packet FROM receipts WHERE rev=%s", (rev,)):
        require(
            ticket["body"]["files"] == digest(files) and ticket["body"]["value"] == digest(value),
            "artifact mismatch",
        )
    require(
        db.execute("SELECT impact FROM assessments WHERE rev=%s", (rev,)).fetchone()
        == (impact(value, e["prior"]),),
        "stale impact",
    )
    head = max((r for r, name in observed if name == "dashboard"), default=None)
    if head == rev:
        require(
            db.execute("SELECT rev,payload FROM current_report").fetchone() == (rev, value),
            "stale dashboard",
        )
