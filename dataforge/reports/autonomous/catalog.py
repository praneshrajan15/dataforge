"""Signed, content-addressed synthetic publications. No HTTP transport."""

from __future__ import annotations

import base64
import csv
import io
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ..contract import Hold
from ..stage import digest

Json = dict[str, Any]
Fields = dict[str, str]
Catalog = dict[str, Json]
Documents = dict[tuple[str, str | None], Any]
Entries = dict[str, list[Any]]


def encode(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def require(ok: object, fact: str) -> None:
    if not ok:
        raise Hold(fact)


def check(packet: Json, key: str) -> Json:
    body = packet["body"]
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(packet["signature"]), encode(body)
        )
    except (ValueError, InvalidSignature) as exc:
        raise Hold("authentic publisher signature") from exc
    if not isinstance(body, dict):
        raise ValueError("Expected a signed object")
    return body


def authorize(grant: Json, minute: int, revoked: bool, *rights: str) -> None:
    require(
        grant["type"] == "synthetic-v1" and grant["objective"] == "payable",
        "approved synthetic objective",
    )
    require(not revoked and grant["opens"] <= minute < grant["expires"], "active grant")
    require(set(rights) <= set(grant["rights"]), "permission for " + ", ".join(rights))
    require(
        0 < grant["days"] <= 366
        and grant["cadence"] > 0
        and grant["sla"] > 0
        and set(grant["readers"]) <= {"sql", "csv", "xlsx"}
        and 0 < len(set(grant["readers"])) == len(grant["readers"]),
        "bounded scope",
    )


def calendar(grant: Json, minute: int) -> Iterator[tuple[str, int]]:
    """Business date and simulated UTC delivery tick are separate axes."""
    start = date.fromisoformat(grant["first"])
    for i in range(grant["days"]):
        tick = grant["origin"] + i * grant["cadence"]
        if tick <= minute:
            yield (start + timedelta(days=i)).isoformat(), tick


def specification(grant: Json, day: str, requested: str) -> str:
    applicable = [k for k in grant["rules"] if k <= day]
    require(applicable, "approved effective date")
    rule = grant["rules"][max(applicable)]
    require(
        rule == requested and rule in ("net", "gross"),
        f"Owner decision for {day}: does {requested!r} include the reserve? "
        "For 10 units with reserve 2, retain 10 or report 8. Approve scope and effective date.",
    )
    if not isinstance(rule, str):
        raise ValueError("Missing policy")
    return rule


class Transport(Protocol):
    def fetch(self, url: str) -> Json: ...


@dataclass
class Disk:
    directory: Path

    def fetch(self, url: str) -> Json:
        path = self.directory / digest(url.encode())
        require(
            path.is_file() and not path.is_symlink() and path.stat().st_size < 2**20,
            "available bounded distribution",
        )
        packet: Json = json.loads(path.read_bytes())
        return packet


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a" and dict(attrs).get("rel") in ("alternate", "version"):
            href = dict(attrs)["href"]
            if href is None:
                raise ValueError("Empty catalog link")
            self.urls.append(href)


def crawl(
    transport: Transport, grant: Json, minute: int, generation: int
) -> tuple[Catalog, list[list[str]]]:
    """Only follow declared navigation. Never interpret document text as instructions."""
    queue = list(grant["roots"])
    visited: set[str] = set()
    records: Catalog = {}
    excluded: list[list[str]] = []
    while queue:
        url = queue.pop(0)
        if url in visited:
            continue
        require(len(visited) < 256, "catalog traversal budget")
        visited.add(url)
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in grant["publishers"]:
            excluded.append([url, "untrusted destination"])
            continue
        try:
            item = check(transport.fetch(url), grant["publishers"][parts.netloc])
            require(
                item["url"] == url
                and item["issued"] <= minute < item["retain_until"]
                and item["purpose"] == grant["objective"],
                "applicable provenance",
            )
            kind, value = item["kind"], item["content"]
            if kind in {"search", "catalog", "feed", "html", "redirect", "bundle"}:
                require(item["epoch"] == generation, "current navigation")
                if kind == "html":
                    doc = Links()
                    doc.feed(value)
                    queue.extend(doc.urls)
                elif kind == "redirect":
                    queue.append(value)
                elif kind == "catalog":
                    queue.extend(d["accessURL"] for d in value["distribution"])
                else:
                    queue.extend(value)
                continue
            require(
                kind in {"release", "report", "observations", "ledger", "template"},
                "recognized publication",
            )
            require(
                item["report"] == grant["report"] and item["origin"] in grant["origins"],
                "authorized source",
            )
            if kind == "release":
                require(item["epoch"] == generation, "current notice")
                queue.extend(value["links"])
            records[url] = item
        except (Hold, ValueError, KeyError, TypeError) as exc:
            excluded.append([url, str(exc)])
    return records, excluded


def select(records: Catalog, day: str) -> Json:
    releases = [v for v in records.values() if v["kind"] == "release" and v["day"] == day]
    require(releases, "current release policy and distribution")
    unique = {digest(encode([r["origin"], r["content"]])) for r in releases}
    require(len(unique) == 1, "resolve contradictory publication evidence")
    return releases[0]


def materials(records: Catalog, release: Json) -> Documents:
    links = release["content"]["links"]
    result = {}
    for link, checksum in links.items():
        doc = records.get(link)
        require(
            doc
            and digest(encode(doc)) == checksum
            and doc["day"] == release["day"]
            and doc["version"] == release["version"]
            and doc["issued"] <= release["issued"],
            "matching historical distribution and version",
        )
        assert doc is not None
        key = doc["kind"], doc.get("reader")
        require(key not in result, "one authoritative distribution per role")
        result[key] = doc["content"]
    return result


# Semantic vocabulary is independent of the physical names and their positions.
LEXICON = {
    "id": {"account", "branch", "district"},
    "base": {"receipts", "takings", "proceeds"},
    "reserve": {"reserve", "retention"},
    "credit": {"allowance", "credit"},
    "used": {"settled", "included", "absorbed", "pending"},
    "manual": {"override", "amendment"},
    "event": {"voucher", "event"},
    "period": {"asof", "period"},
    "value": {"payable", "result"},
}


def roles(names: Iterable[str]) -> Fields:
    result = {}
    for name in names:
        require(
            isinstance(name, str) and re.fullmatch("[a-z][a-z_0-9]{0,40}", name), "safe field name"
        )
        words = set(name.split("_"))
        matches = [key for key, terms in LEXICON.items() if words & terms]
        require(len(matches) == 1 and matches[0] not in result, f"unique meaning for {name}")
        role = matches[0]
        qualifiers = {"units", "cents"} if role == "base" else set()
        require(
            len(words & LEXICON[role]) == 1 and words <= LEXICON[role] | qualifiers,
            f"approved field meaning and unit for {name}",
        )
        result[role] = name
    return result


def table(body: str, keys: tuple[str, ...], day: str) -> tuple[Fields, list[Fields]]:
    lines = csv.reader(io.StringIO(body), strict=True)
    headers = next(lines)
    mapping = roles(headers)
    require(set(mapping) == set(keys), "complete typed header")
    rows = []
    for line in lines:
        item = dict(zip(headers, line, strict=True))
        row = {key: item[name] for key, name in mapping.items()}
        require(
            row["period"] == day and re.fullmatch("[a-z]{1,15}", row["id"]),
            "correct period and business identifier",
        )
        rows.append(row)
    require(0 < len(rows) <= 256, "nonempty bounded population")
    return mapping, rows


def observations(
    docs: Documents, day: str, roster: Iterable[str]
) -> tuple[Entries, int, list[Fields], Fields]:
    left, parts = table(docs["observations", None], ("id", "period", "event", "base"), day)
    right, terms = table(
        docs["ledger", None], ("period", "id", "event", "reserve", "credit", "used", "manual"), day
    )
    require(
        len({"settled", "included", "absorbed", "pending"} & set(right["used"].split("_"))) == 1,
        "event indicator polarity",
    )
    scale = 100 if "cents" in left["base"].split("_") else 1
    require(
        ("cents" in left["base"].split("_")) != ("units" in left["base"].split("_")),
        "declared monetary unit",
    )
    values = {}
    require(
        len({(r["id"], r["event"], r["base"]) for r in parts}) == len(parts),
        "distinct component identity for repeated amounts",
    )
    for term in terms:
        key = term["id"]
        rows = [r for r in parts if r["id"] == key]
        require(
            key not in values
            and 1 <= len(rows) <= 2
            and term["event"]
            and all(r["event"] == term["event"] for r in rows),
            "unique account, day and matching event",
        )
        require(term["used"] in ("0", "1"), f"was voucher {term['event']} already included?")
        inputs = [r["base"] for r in rows] + [
            term[n] for n in ("reserve", "credit", "used", "manual")
        ]
        require(all(re.fullmatch("0|[1-9][0-9]{0,4}", v) for v in inputs), "integer amounts")
        values[key] = [list(map(int, inputs[:-4])), *map(int, inputs[-4:])]
    require(set(values) == set(roster) == {r["id"] for r in parts}, "complete approved population")
    return values, scale, [left, right], {t["id"]: t["event"] for t in terms}


def unpack(text: str) -> bytes:
    return base64.b64decode(text, validate=True)
