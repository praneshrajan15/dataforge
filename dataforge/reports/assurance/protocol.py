"""Wire contract for the disposable publisher and recipient services."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import openpyxl
import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from psycopg import Connection

Json = dict[str, Any]
DB = Connection[tuple[Any, ...]]
Grid = list[list[Any]]


COLUMNS = ("component", "amount", "credit", "flag", "analyst")
AUDIENCES = ("archive", "dashboard", "decision")


def must(condition: object, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def wire(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(value: object) -> str:
    return hashlib.sha256(wire(value)).hexdigest()


def sign(private: Ed25519PrivateKey, data: object) -> Json:
    return {"body": data, "signature": private.sign(wire(data)).hex()}


def authentic(packet: Json, key: str) -> Json:
    body = packet["body"]
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
        bytes.fromhex(packet["signature"]), wire(body)
    )
    if not isinstance(body, dict):
        raise ValueError("Expected a signed object")
    return body


def connection(root: Path) -> DB:
    must(
        os.environ.get("GITHUB_ACTIONS") == "true"
        and Path(root).resolve() == Path(root)
        and re.fullmatch("/tmp/assurance/[a-z0-9]+", str(root)),
        "hosted synthetic workspace",
    )
    return psycopg.connect(host="/tmp/assurance/socket", dbname=Path(root).name, autocommit=True)


def authority(db: DB) -> Json:
    owner, packet = next(db.execute("SELECT owner,mandate FROM authority"))
    grant = authentic(packet, owner)
    must(
        grant["installation"] == db.info.dbname and grant["type"] == "synthetic-v2",
        "mandate context",
    )
    return grant


def live(db: DB, grant: Json, rights: Sequence[str] = ()) -> int:
    moment, revoked = next(db.execute("SELECT tick(),revoked FROM control"))
    must(
        not revoked
        and grant["opens"] <= moment < grant["expires"]
        and set(rights) <= set(grant["rights"]),
        "authorization",
    )
    if type(moment) is not int:
        raise ValueError("Invalid authority clock")
    return moment


def page(db: DB, url: str, grant: Json) -> Json:
    must(url.startswith("https://bureau.invalid/"), "permitted origin")
    row = db.execute("SELECT packet FROM pages WHERE url=%s", (url,)).fetchone()
    if row is None:
        raise ValueError("missing publication " + url)
    doc = authentic(row[0], grant["publisher"])
    must(doc["url"] == url and doc["installation"] == grant["installation"], "publisher identity")
    return doc


def retrieve(db: DB, grant: Json, ref: Json) -> Json:
    item = page(db, ref["url"], grant)
    must(sha(item) == ref["digest"], "distribution changed")
    return item


def decode_grid(
    header: Sequence[Any], data: Iterable[Sequence[Any]], declaration: Json, grant: Json
) -> Grid:
    must(
        len(header) == len(set(header)) == len(COLUMNS)
        and set(header) == set(declaration)
        and declaration in grant["dictionaries"],
        "owner-approved field meaning, scale and polarity",
    )
    bindings = [declaration[h] for h in header]
    roles = [entry[0] for entry in bindings]
    must(set(roles) == set(COLUMNS), "complete dictionary")
    rows = []
    for row in data:
        decoded = {}
        for (name, unit), value in zip(bindings, row, strict=True):
            if name == "component":
                must(
                    isinstance(value, str) and re.fullmatch("[a-z0-9]{1,24}", value),
                    "component identity",
                )
                decoded[name] = value
            else:
                must(re.fullmatch("0|[1-9][0-9]{0,6}", str(value)), "integer measure")
                value = int(value)
                if name == "flag":
                    must(unit in ("pending", "settled") and value in (0, 1), "indicator")
                    value = 1 - value if unit == "pending" else value
                else:
                    must(
                        unit in ("units", "cents") and (unit == "units" or value % 100 == 0),
                        "exact unit conversion",
                    )
                    value //= 100 if unit == "cents" else 1
                decoded[name] = value
        rows.append([decoded[k] for k in COLUMNS])
    must(
        0 < len(rows) <= 8 and len(rows) == len({r[0] for r in rows}),
        "one observation per component",
    )
    return sorted(rows)


def read_formats(db: DB, grant: Json, doc: Json) -> Grid:
    header: Sequence[Any]
    rows: Sequence[Sequence[Any]]
    sources = doc["sources"]
    must(set(sources) == set(grant["formats"]), "authorized surfaces")
    sample = None
    for kind, item in sources.items():
        if kind == "csv":
            header, *rows = csv.reader(io.StringIO(item), strict=True)
        elif kind == "xlsx":
            book = openpyxl.load_workbook(
                io.BytesIO(base64.b64decode(item, validate=True)), read_only=True, keep_links=False
            )
            must(book.sheetnames == ["Components"], "permitted template")
            header, *rows = book.worksheets[0].values
            book.close()
        elif kind == "sql":
            header = item["fields"]
            rows = [
                r[0]
                for r in db.execute(
                    "SELECT cells FROM source_rows WHERE revision=%s ORDER BY ordinal",
                    (doc["rev"],),
                )
            ]
            must(sha(rows) == item["data"], "source table version")
        else:
            raise ValueError("unapproved reader")
        values = decode_grid(header, rows, doc["dictionary"], grant)
        must(sample is None or sample == values, "equivalent linked inputs")
        sample = values
    must(sample, "source rows")
    if sample is None:
        raise ValueError("Missing source")
    return sample


def verify_history(grant: Json, records: list[tuple[Json, Json]]) -> set[tuple[int, str]]:
    """Each receipt and its independent observation bind the previous signed event."""
    prev = ""
    seen = set()
    for ticket, observation in records:
        receipt = authentic(ticket, grant["receiver"])
        observed = authentic(observation, grant["witness"])
        identity = receipt["revision"], receipt["reader"]
        must(
            identity not in seen
            and receipt["reader"] in AUDIENCES
            and receipt["previous"] == prev
            and receipt["mandate"] == sha(grant)
            and observed["ticket"] == sha(ticket)
            and observed["value"] == receipt["value"]
            and observed["at"] >= receipt["at"],
            "receipt continuity",
        )
        seen.add(identity)
        prev = sha(ticket)
    return seen


def fence(db: DB, grant: Json, rev: int, action: str) -> int:
    # The clock advances independently, including while staging.
    db.execute("SELECT pg_advisory_xact_lock(3501)")
    moment = live(db, grant, ["read", "retain", action])
    must(
        not db.execute("SELECT 1 FROM holds WHERE revision=%s", (rev,)).fetchone(),
        "independent hold or uncertain acceptance",
    )
    return moment
