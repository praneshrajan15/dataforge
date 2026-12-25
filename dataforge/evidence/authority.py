"""Authenticate one offline edition. Only the steward supplies the trust pin and clock."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dataforge.transactions.strict_json import decode

NAME = r"[A-Za-z][A-Za-z0-9_]{0,63}"
HEX = r"[0-9a-f]{64}"
DAY = r"(?:0|[1-9][0-9]{0,8})"
ROLES = {"notices", "history", "readings", "calibrations", "decisions"}
Record = dict[str, Any]


def wire(value: object) -> bytes:
    """Canonical bytes used by this protocol for signatures and plan identities."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(raw: bytes) -> str:
    """Return the lowercase SHA-256 identity of exact bytes."""
    return hashlib.sha256(raw).hexdigest()


def require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def fields(obj: Any, names: str) -> None:
    require(isinstance(obj, dict) and set(obj) == set(names.split()), f"Expected fields {names}")


def matches(value: Any, regex: str) -> bool:
    return isinstance(value, str) and re.fullmatch(regex, value) is not None


def tick(value: Any) -> int:
    if type(value) is not int or not 0 <= value < 10**9:
        raise ValueError("Expected a nonnegative business tick below one billion.")
    return value


def read(path: Path) -> bytes:
    require(
        path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
        "Use an absolute, unredirected local snapshot.",
    )
    with path.open("rb") as stream:
        raw = stream.read(2**20 + 1)
    require(len(raw) <= 2**20, "Snapshot exceeds 1 MiB.")
    return raw


def _verify(key: str, envelope: Record) -> bool:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise ValueError("Install the standing extra for evidence verification.") from exc
    fields(envelope, "body signature")
    if not matches(key, HEX) or not matches(envelope["signature"], HEX + HEX):
        return False
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(envelope["signature"]), wire(envelope["body"])
        )
    except InvalidSignature:
        return False
    return True


def mandate(raw: bytes, target: Path, before: bytes, *, partial: bool = False) -> Record:
    """Check the independently controlled grant before opening the capture."""
    grant: Record = decode(raw)
    require(isinstance(grant, dict), "Missing steward grant.")
    require(tick(grant.setdefault("queries", 0)) <= 12, "At most twelve register requests.")
    fields(
        grant,
        "v reader column root target source_sha256 as_of expires edition effects limit previous queries"
        + (" budget available capture_sha256" if partial else "")
        + (" stream" if partial and "stream" in grant else ""),
    )
    require(
        tick(grant["v"]) == (2 if partial else 1) and matches(grant["root"], HEX),
        "Invalid grant version or pin.",
    )
    require(matches(grant["reader"], NAME) and matches(grant["column"], NAME), "Invalid objective.")
    require(
        str(target) == grant["target"]
        and target.suffix.lower() == ".csv"
        and grant["source_sha256"] == digest(before),
        "Wrong or stale export.",
    )
    require(tick(grant["as_of"]) <= tick(grant["expires"]), "Expired authority.")
    tick(grant["edition"])
    require(tick(grant["limit"]) <= 512, "Inspection limit exceeds 512 documents.")
    effects = grant["effects"]
    require(
        isinstance(effects, list)
        and all(isinstance(e, str) for e in effects)
        and set(effects) <= {"fill", "replace", "clear", "amend"},
        "Unknown effect.",
    )
    previous = grant["previous"]
    if previous is not None:
        fields(previous, "txn_id head")
        require(all(matches(v, HEX) for v in previous.values()), "Invalid predecessor.")
    return grant


@dataclass(frozen=True)
class Capture:
    """Current standing, raw originals, verified coverage and excluded material."""

    key: str
    date: str
    anchors: str
    documents: dict[str, Record]
    closures: dict[str, tuple[int, set[str]]]
    powers: dict[str, set[str]]
    rejected: dict[str, str]


def admit(grant: Record, raw: bytes, *, partial: bool = False) -> Capture:
    """Verify origin, current authority and control totals separately from applicability."""
    packet = decode(raw)
    fields(packet, "charter materials")
    pages = packet["materials"]
    require(
        isinstance(pages, list) and len(pages) <= grant["limit"], "Inspection budget exhausted."
    )
    require(_verify(grant["root"], packet["charter"]), "Untrusted charter.")
    charter = packet["charter"]["body"]
    fields(
        charter, "edition reader column as_of text files anchors" + (" catalog" if partial else "")
    )
    catalog = charter["catalog"] if partial else {}
    require(isinstance(catalog, dict) and len(catalog) <= 12, "Invalid page inventory.")
    require(matches(charter["anchors"], HEX), "Missing protected register identity.")
    now = grant["as_of"]
    require(
        tick(charter["edition"]) == grant["edition"]
        and tick(charter["as_of"]) == now
        and all(charter[k] == grant[k] for k in ("column", "reader")),
        "Stale or out-of-scope charter.",
    )
    require(isinstance(charter["text"], str), "Missing charter text.")
    lines = charter["text"].splitlines()
    identity = re.fullmatch(
        rf"Identify records by ({NAME}) and date them by ({NAME})\.", lines[0] if lines else ""
    )
    if not identity:
        raise ValueError("Missing key and business date declaration.")
    powers: dict[str, set[str]] = {}
    closures: dict[str, tuple[int, set[str]]] = {}
    for line in lines[1:]:
        power = re.fullmatch(rf"({HEX}) may issue ([a-z, ]+) through ({DAY})\.", line)
        if power:
            issuer, roles, until = power.groups()
            allowed = set(roles.split(", "))
            require(
                issuer not in powers and allowed <= ROLES, "Conflicting or unsupported delegation."
            )
            powers[issuer] = allowed if int(until) >= now else set()
            continue
        control = re.fullmatch(
            rf"All ({NAME}) decisions must be registered here\. Through ({DAY}) we recorded (.+)\.",
            line,
        )
        if not control:
            raise ValueError("Unsupported charter clause.")
        channel, cutoff, members = control.groups()
        ids = [] if members == "none" else members.split(", ")
        require(
            channel not in closures
            and len(set(ids)) == len(ids)
            and all(matches(i, HEX) for i in ids),
            "Invalid register control.",
        )
        closures[channel] = int(cutoff), set(ids)
    files = charter["files"]
    require(
        isinstance(files, list)
        and all(matches(i, HEX) for i in files)
        and len(set(files)) == len(files),
        "Invalid primary capture.",
    )
    documents: dict[str, Record] = {}
    rejected: dict[str, str] = {}
    primary: set[str] = set()
    for page in pages:
        fields(page, "body signature")
        doc = page["body"]
        fields(doc, "issuer edition column reader recorded name text")
        fingerprint = digest(wire(doc))
        issuer = doc["issuer"]
        reason = ""
        if not _verify(issuer, page):
            reason = "bad signature"
        elif tick(doc["edition"]) != grant["edition"] or any(
            doc[k] != grant[k] for k in ("reader", "column")
        ):
            reason = "outside current scope"
        elif tick(doc["recorded"]) > now:
            reason = "recorded after cutoff"
        elif not powers.get(issuer):
            reason = "no current delegation"
        if reason:
            rejected[digest(wire(page))] = reason
            continue
        require(matches(doc["name"], NAME) and isinstance(doc["text"], str), "Invalid document.")
        if fingerprint in documents:
            continue
        if not doc["text"].startswith("Decisions for "):
            primary.add(fingerprint)
        elif "decisions" not in powers[issuer]:
            rejected[fingerprint] = "cannot issue decisions"
            continue
        documents[fingerprint] = doc
    require(
        primary <= set(files) and set(files) - primary <= catalog.keys(),
        "Missing or unaccounted primary document. Check edition and authority.",
    )
    return Capture(
        identity[1], identity[2], charter["anchors"], documents, closures, powers, rejected
    )
