"""Disposable services with separate keys and an edition-pinned recipient."""

from __future__ import annotations

import argparse
import base64
import csv
import io
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg.types.json import Jsonb

from .admission import admit
from .ports import Installation, connect, digest, impact, read, require, required, sign


def render(formats: list[str], values: dict[str, Any]) -> dict[str, Any]:
    files: dict[str, Any] = {}
    data = [[k, *v] for k, v in sorted(values.items())]
    if "csv" in formats:
        out = io.StringIO()
        safe_rows = [
            [
                f"'{cell}"
                if isinstance(cell, str) and cell[:1] in {"=", "+", "-", "@", "\t", "\r"}
                else cell
                for cell in row
            ]
            for row in data
        ]
        csv.writer(out).writerows([["reference", "minimum", "maximum"], *safe_rows])
        files["csv"] = out.getvalue()
    if "sql" in formats:
        files["sql"] = data
    if "xlsx" in formats:
        import openpyxl

        book = openpyxl.Workbook()
        source = book.worksheets[0]
        source.title = "Amounts"
        source.append(["reference", "low", "high"])
        sheet = book.create_sheet("Reader")
        sheet.append(["reference", "low", "high", "exact"])
        for i, row in enumerate(data, 2):
            source.append(row)
            sheet.append([row[0], f"=Amounts!B{i}", f"=Amounts!C{i}", f"=IF(B{i}=C{i},1,0)"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "edition.xlsx"
            book.save(path)
            subprocess.run(
                ["/usr/bin/python3", str(Path(__file__).with_name("calculate.py")), str(path)],
                check=True,
                timeout=30,
            )
            files["xlsx"] = base64.b64encode(path.read_bytes()).decode()
    return files


def inspect(files: dict[str, Any], values: dict[str, Any]) -> None:
    for kind, body in files.items():
        if kind == "xlsx":
            import openpyxl

            data = base64.b64decode(body, validate=True)
            formulas = openpyxl.load_workbook(io.BytesIO(data))["Reader"]
            actual = openpyxl.load_workbook(io.BytesIO(data), data_only=True)["Reader"]
            require(
                all(c.data_type == "f" for row in list(formulas.rows)[1:] for c in row[1:]),
                "lost formulas",
            )
            observed = []
            for key, low, high, exact in list(actual.values)[1:]:
                require(exact == int(low == high), "cached certainty")
                observed.append([key, low, high])
        elif kind == "csv":
            observed = [
                [r["reference"], int(r["minimum"]), int(r["maximum"])]
                for r in csv.DictReader(io.StringIO(body), strict=True)
            ]
        elif kind == "sql":
            observed = body
        else:
            raise ValueError("unknown reader")
        require(sorted(observed) == sorted([k, *v] for k, v in values.items()), "stale artifact")


def service_lookup(lab: Installation, key: Ed25519PrivateKey) -> None:
    db = lab.db
    with db.transaction():
        lab.lock()
        row = db.execute(
            "SELECT rev,id,query FROM inquiries LEFT JOIN answers USING(rev,id) "
            "WHERE packet IS NULL ORDER BY rev DESC LIMIT 1"
        ).fetchone()
        if not row:
            return
        rev, ident, q = row
        lab.active()
        now = lab.time("lookup", "retain")
        e = lab.events()[rev]
        (offer,) = [f for f in e["menu"] if f["id"] == ident]
        end = now + offer["delay"]
        require(
            q["at"] == now
            and q["grant"] == lab.pin
            and q["edition"] == digest(e)
            and q["cost"] == offer["cost"]
            and offer["purpose"] == "report"
            and end < min(offer["until"], lab.grant["until"])
            and lab.consumed() <= lab.grant["limit"],
            "unapproved inquiry",
        )
        answer = required(
            db.execute("SELECT fragment FROM vault WHERE rev=%s AND id=%s", (rev, ident)).fetchone()
        )[0]
        packet = sign(key, {"at": end, "request": digest(q), "text": answer})
        db.execute("INSERT INTO answers VALUES(%s,%s,%s)", (rev, ident, Jsonb(packet)))
        db.execute("UPDATE clock SET t=%s", (end,))


def publish(lab: Installation, key: Ed25519PrivateKey) -> None:
    db = lab.db
    row = db.execute(
        "SELECT rev,proposal FROM attempts LEFT JOIN editions USING(rev) "
        "LEFT JOIN blocked USING(rev) WHERE payload IS NULL AND reason IS NULL "
        "ORDER BY rev DESC LIMIT 1"
    ).fetchone()
    if not row:
        return
    rev, p = row
    values = p["decision"]["values"]
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        lab.active()
        lab.time("calculate", "publish")
        rows, history, docs, *_ = lab.materials(rev, audit=True)
        require(p["evidence"] == lab.context[rev] and p["grant"] == lab.pin, "stale evidence")
        admit(lab.grant, p["decision"], rows, history, docs)
    files = render(lab.grant["formats"], values)
    inspect(files, values)
    with db.transaction():
        lab.lock()
        lab.active()
        now = lab.time("publish", "calculate")
        events = lab.events()
        e = events[rev]
        if e["withheld"] or db.execute("SELECT 1 FROM blocked WHERE rev=%s", (rev,)).fetchone():
            return
        lab.materials(rev, audit=True)
        require(
            p["evidence"] == lab.context[rev]
            and p["grant"] == lab.pin
            and p["edition"] == digest(e)
            and p["previous"] == e["previous"],
            "stale proposal",
        )
        if e.get("withdraws"):
            lab.time("withdraw")
        if rev < max(events) or now > e["at"] + lab.grant["sla"]:
            lab.time("recover")
        if db.execute("SELECT 1 FROM editions WHERE rev=%s", (rev,)).fetchone():
            return
        db.execute("INSERT INTO editions VALUES(%s,%s,%s)", (rev, Jsonb(values), Jsonb(files)))
        for label, (lo, hi) in values.items():
            db.execute("INSERT INTO cells VALUES(%s,%s,%s,%s)", (rev, label, lo, hi))
        db.execute(
            "INSERT INTO assessments VALUES(%s,%s)", (rev, Jsonb(impact(values, e["prior"])))
        )
        audiences = ["archive", "decision"]
        if rev == max(r for r, d in events.items() if not d["withheld"]):
            require(
                db.execute(
                    "INSERT INTO current_report VALUES(true,%s,%s) ON CONFLICT(singleton) "
                    "DO UPDATE SET rev=excluded.rev,payload=excluded.payload "
                    "WHERE current_report.rev<excluded.rev",
                    (rev, Jsonb(values)),
                ).rowcount
                == 1,
                "board rollback",
            )
            audiences.append("dashboard")
        last = db.execute("SELECT packet FROM receipts ORDER BY seq DESC LIMIT 1").fetchone()
        before = digest(last[0]) if last else ""
        for name in audiences:
            ticket = sign(
                key,
                {
                    "rev": rev,
                    "reader": name,
                    "at": now,
                    "grant": lab.pin,
                    "files": digest(files),
                    "value": digest(values),
                    "previous": before,
                    "proposal": digest(p),
                },
            )
            db.execute(
                "INSERT INTO receipts(rev,reader,packet) VALUES(%s,%s,%s)",
                (rev, name, Jsonb(ticket)),
            )
            before = digest(ticket)


def observe(workspace: str, lab: Installation, key: Ed25519PrivateKey) -> None:
    pending = lab.db.execute(
        "SELECT rev,reader,r.packet FROM receipts r LEFT JOIN witnessed w "
        "USING(rev,reader) WHERE w.packet IS NULL ORDER BY seq"
    ).fetchall()
    if not pending:
        return
    with connect(workspace) as fresh, fresh.transaction():
        fresh.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        for rev, name, ticket in pending:
            r = read(ticket, lab.grant["receiver"])
            value, files = required(
                fresh.execute("SELECT payload,files FROM editions WHERE rev=%s", (rev,)).fetchone()
            )
            require(
                r["value"] == digest(value)
                and r["files"] == digest(files)
                and set(files) == set(lab.grant["formats"]),
                "incorrect edition",
            )
            if name == "archive":
                inspect(files, value)
                rows = fresh.execute("SELECT name,lo,hi FROM cells WHERE rev=%s", (rev,)).fetchall()
                require({k: [a, b] for k, a, b in rows} == value, "incorrect table")
            elif name == "decision":
                actual = required(
                    fresh.execute("SELECT impact FROM assessments WHERE rev=%s", (rev,)).fetchone()
                )[0]
                require(
                    actual == impact(value, lab.events()[rev]["prior"]), "incorrect prior decision"
                )
            else:
                require(
                    fresh.execute("SELECT rev,payload FROM current_report").fetchone()
                    == (rev, value),
                    "stale head",
                )
            w = sign(
                key, {"ticket": digest(ticket), "value": digest(value), "at": lab.time("audit")}
            )
            lab.db.execute("INSERT INTO witnessed VALUES(%s,%s,%s)", (rev, name, Jsonb(w)))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["recipient", "observer", "broker"])
    parser.add_argument("workspace")
    parser.add_argument("--key-file", type=Path, default=Path("key"))
    args = parser.parse_args()
    key_path = args.key_file
    if key_path.stat().st_mode & 0o077:
        raise SystemExit(f"Refusing world/group-readable key file: {key_path}")
    key = Ed25519PrivateKey.from_private_bytes(key_path.read_bytes())
    lab = Installation(args.workspace)
    while True:
        if args.role == "recipient":
            publish(lab, key)
        elif args.role == "observer":
            observe(args.workspace, lab, key)
        else:
            service_lookup(lab, key)
        time.sleep(0.08)
