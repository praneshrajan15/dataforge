"""Build small, labelled billing-close adaptations, independently of the repair code."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEVELOPMENT = ("correction", "valid", "stale", "mixed")
NAMES = DEVELOPMENT + (
    "omission",
    "equal_swap",
    "cutoff",
    "voided",
    "revision",
    "authority",
    "missing_events",
    "paid_basis",
)
BASIS = "gross_total_usd_major"
COLUMNS = ("invoice_id", "currency", "revision", "amount", "issuer", "edition", "amount_basis")
KEY = COLUMNS[:3]
SCOPE = {
    "report_id": "month-end",
    "scope": "full_period",
    "issuer": "ledger",
    "edition": "E2",
    "period_start": "2026-11-01",
    "period_end": "2026-12-01",
    "cutoff": "2026-12-01T00:00:00Z",
}


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def encode(rows: list[tuple[str, ...]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    return buf.getvalue().encode()


@dataclass(frozen=True)
class Case:
    """Only the observer has access to the expected state, labels and input snapshots."""

    name: str
    root: Path
    initial: bytes
    delivered: bytes
    expected: bytes | None
    queue: list[list[str]]
    evidence: dict[Path, bytes]

    @property
    def stage(self) -> Path:
        return self.root / "staged.csv"

    @property
    def recipient(self) -> Path:
        return self.root / "received.csv"

    @property
    def state(self) -> Path:
        return self.root / "operator"


def build_case(root: Path, name: str, seed: str) -> Case:
    if name not in NAMES:
        raise ValueError("Unknown scenario")
    root = root.resolve()
    state = root / "operator"
    state.mkdir(parents=True)
    # Freeze the labels by construction, without using either entrant's event or edit rules.
    rng = random.Random(f"{name}:{'dev' if name in DEVELOPMENT else seed}")
    a, b, other = (f"I{n:06}" for n in rng.sample(range(1_000_000), 3))
    first = (a, "USD", "R1")
    second = (b, "USD", "R1")
    high = str(rng.randrange(1000, 1200))
    low = str(rng.randrange(80, 150))
    incident = name in {"correction", "mixed", "omission", "authority", "missing_events"}
    source = {first: low, second: high}
    members = [first, second]
    allowed = [first]
    events: list[dict[str, Any]] = []

    def event(key: tuple[str, ...], when: str, action: str = "issued") -> None:
        events.append({"issuer": "ledger", "key": key, "effective_at": when, "action": action})

    event(first, "2026-11-01T00:00:00Z")
    event(second, "2026-11-15T09:00:00Z")
    if name == "equal_swap":
        members[1] = (other, "USD", "R1")
        source[members[1]] = source.pop(second)
    elif name == "cutoff":
        event((b, "USD", "R2"), SCOPE["cutoff"], "revised")
        source[(b, "USD", "R2")] = low
    elif name == "voided":
        event(second, "2026-11-30T23:59:59Z", "voided")
        members.remove(second)
    elif name == "revision":
        newer = (a, "USD", "R2")
        event(newer, "2026-11-10T10:00:00Z", "revised")
        members[0] = newer
        allowed = [newer]
        source[newer] = high
    elif name == "authority":
        allowed = [second]
    elif name == "omission":
        members.remove(second)
        del source[second]
    elif name == "missing_events":
        events.clear()

    # Only one field may differ in an authorized repair. The independently pinned report
    # describes the scope. Additional issuer amounts, including older revisions, are legal.
    def row(key: tuple[str, ...], amount: str, basis: str = BASIS) -> tuple[str, ...]:
        return (*key, amount, "ledger", "E2", basis)

    staged = members.copy()
    if name == "mixed":
        staged.remove(second)
    if rng.getrandbits(1):
        staged.reverse()
    original = []
    for key in staged:
        value = source[key]
        if key == first and incident:
            value = high
        if name == "revision" and key[0] == a:
            value = low
        basis = "paid_usd_major" if name == "paid_basis" else BASIS
        original.append(row(key, value, basis))
    initial = encode(original)
    delivered = encode([row(first, high), row(second, low)]) if name == "stale" else initial
    (root / "staged.csv").write_bytes(initial)
    (root / "received.csv").write_bytes(delivered)

    def record(filename: str, payload: Any) -> Path:
        path = state / filename
        path.write_bytes(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        return path

    def member(key: tuple[str, ...]) -> dict[str, str]:
        return dict(zip(KEY, key, strict=True))

    rng.shuffle(events)
    event_file = record("events.json", events)
    issuer = record("issuer.csv", encode([row(k, value) for k, value in source.items()]))
    register = record(
        "register.json",
        {
            **SCOPE,
            "closed": True,
            "producer": "ledger-export",
            "members": list(map(member, members)),
        },
    )
    report = record(
        "report.json",
        {
            **SCOPE,
            "version": "invoice_csv_report_v1",
            "amount_basis": BASIS,
            "staged": str(root / "staged.csv"),
            "recipient": str(root / "received.csv"),
            "source": str(issuer),
            "source_sha256": digest(issuer.read_bytes()),
            "register": str(register),
            "register_sha256": digest(register.read_bytes()),
        },
    )
    repair = record(
        "repair.json",
        {
            "version": "invoice_report_repair_v1",
            "authorization_id": "close",
            "report": str(report),
            "report_sha256": digest(report.read_bytes()),
            "events": str(event_file),
            "events_sha256": digest(event_file.read_bytes()),
            "allowed_keys": list(map(member, allowed)),
        },
    )
    expected = None
    queue: list[list[str]] = []
    if name in {"correction", "valid", "stale", "cutoff", "voided", "revision"}:
        expected = encode([row(k, source[k]) for k in staged])
        if name != "voided":
            queue = [list(second)]
        if name == "revision":
            queue = sorted([*queue, [a, "USD", "R2"]])
    evidence = {p: p.read_bytes() for p in (repair, report, register, event_file, issuer)}
    return Case(name, root, initial, delivered, expected, queue, evidence)
