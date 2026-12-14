"""A standing local mandate. Only signed observations can change between editions."""

from __future__ import annotations

import csv
import io
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from .contract import Cell, Contract, Decision, Hold, Name, Quantity, Record, Rule, reconcile
from .publication import Edition, Hash, Permits
from .receiver import parse
from .runner import Coordination
from .stage import digest

MAX_PACKET = 8_388_608
DOMAIN = b"dataforge.report.observation.v1\0"


class Mandate(Record):
    """Frozen by local activation. No operation, destination or limit comes from a packet."""

    version: Literal[1]
    stream: UUID
    public_key: Hash
    account: str
    container: str
    name: str
    client_id: UUID
    coordinator: Coordination | None = None
    inbox: str | None = Field(default=None, min_length=1, max_length=4096)
    first_version: str = Field(min_length=1, max_length=256)
    first_period: date
    interval: Literal["days", "months"]
    stride: int = Field(ge=1, le=366)
    rolling: tuple[Name, ...] = Field(min_length=1, max_length=256)
    expires: AwareDatetime
    max_age_seconds: int = Field(ge=1, le=31_622_400)
    max_releases: int = Field(ge=1, le=10000)
    max_superseded: int = Field(default=0, ge=0, le=32)
    total_edits: int = Field(ge=1, le=1_000_000)
    max_delta: dict[Name, Quantity]
    allow_recovery: bool = False
    share_progress: bool = False
    witness_checkpoints: bool = False

    @model_validator(mode="after")
    def limits(self) -> Mandate:
        if (
            len(set(self.rolling)) != len(self.rolling)
            or not self.max_delta
            or not all(self.max_delta.values())
        ):
            raise ValueError("Declare unique rolling series and positive per-series bounds")
        return self

    def shift(self, original: date, index: int) -> date:
        try:
            if self.interval == "days":
                return original + timedelta(days=self.stride * index)
            year, month = divmod(original.year * 12 + original.month - 1 + self.stride * index, 12)
            if original.day > monthrange(year, month + 1)[1]:
                raise Hold("Specify an unambiguous monthly calendar")
            return date(year, month + 1, original.day)
        except (OverflowError, ValueError) as exc:
            raise Hold("Unsupported report calendar") from exc

    def check_template(self, template: Contract) -> None:
        names = {c.series for c in template.roster}
        editable = {c.series for c in template.roster if c.rule}
        if (
            not set(self.rolling) <= names
            or editable != set(self.max_delta)
            or not editable
            or not template.max_edits
        ):
            raise Hold("Mandate does not cover exactly the editable series")


class ObservationPacket(Record):
    """Produced by the existing issuer automation. Deltas are cumulative from the issued version."""

    stream: UUID
    issuer: Name
    feed: Name
    basis: str = Field(min_length=1, max_length=128)
    number: int = Field(ge=1, le=10000)
    previous: Hash | None
    observed: AwareDatetime
    period: date
    base_version: str = Field(min_length=1, max_length=256)
    base_sha256: Hash
    facts: str = Field(min_length=1, max_length=MAX_PACKET)
    supersedes: tuple[Hash, ...] = Field(default=(), max_length=32)

    def message(self) -> bytes:
        return DOMAIN + self.model_dump_json(exclude_defaults=True).encode()


def decode_signed(envelope: bytes, public_key: str) -> ObservationPacket:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not 64 < len(envelope) <= MAX_PACKET:
        raise Hold("Invalid packet length")
    signed = envelope[64:]
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(envelope[:64], signed)
    except InvalidSignature as exc:
        raise Hold("Unverified issuer signature") from exc
    if not signed.startswith(DOMAIN):
        raise Hold("Wrong observation type")
    packet = ObservationPacket.model_validate_json(signed[len(DOMAIN) :])
    if packet.message() != signed or (packet.number == 1) != (packet.previous is None):
        raise Hold("Invalid canonical observation or sequence")
    return packet


def authenticate(envelope: bytes, grant: Mandate, template: Contract) -> ObservationPacket:
    packet = decode_signed(envelope, grant.public_key)
    if packet.stream != grant.stream or (packet.issuer, packet.feed, packet.basis) != (
        template.issuer,
        template.feed,
        template.basis,
    ):
        raise Hold("Issuer, feed, encoding or method changed")
    return packet


class Head(Record):
    """Last fully verified packet. The receiver and the publisher must agree before advancement."""

    number: int = Field(ge=1, le=10000)
    packet: Hash
    observed: AwareDatetime
    index: int = Field(ge=0, le=9999)
    base_version: str
    base_sha256: Hash
    version: str
    sha256: Hash
    result: str = Field(pattern="^(delivered|unchanged|recovered|replayed)$")
    shared_predecessor: bool
    edits: int = Field(ge=0, le=10000)
    spent: int = Field(ge=0, le=1_000_000)


def advance(grant: Mandate, p: ObservationPacket, head: Head | None, now: datetime) -> int:
    """Advance the publication sequence and the business calendar independently."""
    gap = p.number - (1 if head is None else head.number + 1)
    links = (p.previous, *p.supersedes)
    if (
        not 0 <= gap <= grant.max_superseded
        or gap >= len(links)
        or links[gap] != (head.packet if head else None)
        or (gap and (not head or p.period != grant.shift(grant.first_period, head.index)))
        or len(set(links)) != len(links)
    ):
        raise Hold("Missing, replayed or forked observation")
    if p.number > grant.max_releases:
        raise Hold("Release allowance exhausted")
    if (
        not p.observed
        <= now
        < min(grant.expires, p.observed + timedelta(seconds=grant.max_age_seconds))
    ):
        raise Hold("Future, expired or stale observation")
    if head is None:
        if p.base_version != grant.first_version:
            raise Hold("Unapproved initial edition")
        index = 0
    else:
        if p.observed <= head.observed:
            raise Hold("Observation clock did not advance")
        if p.period == grant.shift(grant.first_period, head.index):
            index = head.index
            if (p.base_version, p.base_sha256) != (head.base_version, head.base_sha256):
                raise Hold("Revision lost its original baseline")
        else:
            index = head.index + 1
            if p.base_version in (head.base_version, head.version):
                raise Hold("A new period needs a new publisher edition")
    if p.period != grant.shift(grant.first_period, index) or p.period > p.observed.date():
        raise Hold("Skipped, future or unexpected reporting period")
    return index


@dataclass(frozen=True)
class RevisionPlan:
    contract: Contract
    source: bytes
    permit: Permits
    decision: Decision
    index: int

    @property
    def edits(self) -> int:
        return len(self.decision.edits)


def compile_revision(
    grant: Mandate,
    template: Contract,
    p: ObservationPacket,
    index: int,
    baseline: Edition,
    current: Edition,
    spent: int,
) -> RevisionPlan:
    """Recompute from the immutable publisher original. Diff against the live verified edition."""
    if baseline.version != p.base_version or digest(baseline.body) != p.base_sha256:
        raise Hold("Unverified publisher edition")
    issued = parse(baseline.body)
    live = parse(current.body)
    cells = []
    for c in template.roster:
        period = grant.shift(c.period, index) if c.series in grant.rolling else c.period
        key = c.series, period.isoformat()
        if key not in issued or (index == 0 and issued[key] != c.issued):
            raise Hold("Issued roster differs from the calendar or initial contract")
        if not c.rule and c.series not in grant.rolling and issued[key] != c.issued:
            raise Hold("Fixed exception changed")
        cells.append(Cell(series=c.series, period=period, issued=issued[key], rule=c.rule))
    if list(issued) != [cell.key for cell in cells] or list(live) != list(issued):
        raise Hold("Unexpected population or ordering")

    def contract(roster: list[Cell]) -> Contract:
        return Contract(
            version=1,
            feed=template.feed,
            issuer=template.issuer,
            basis=template.basis,
            edition=f"{p.period.isoformat()}/{p.number}",
            roster=tuple(roster),
            max_edits=template.max_edits,
        )

    anchored = contract(cells)
    calculation = reconcile(anchored, baseline.body, p.facts.encode())
    desired = calculation.values
    effective = []
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["series", "period", "value"])
    for cell in cells:
        wanted = desired[cell.key]
        before = live[cell.key]
        rule = None
        if cell.rule:
            # Bound both the single step and total excursion from the original.
            if max(abs(wanted - before), abs(wanted - cell.issued)) > grant.max_delta[cell.series]:
                raise Hold("Series change outside delegated bounds")
            writer.writerow([*cell.key, wanted])
            rule = Rule(source=cell.series, op="replace", rounding="exact")
        elif before != wanted:
            raise Hold("Protected value changed")
        effective.append(Cell(series=cell.series, period=cell.period, issued=before, rule=rule))
    policy = contract(effective)
    source = buf.getvalue().encode()
    check = reconcile(policy, current.body, source)
    if check.values != desired or spent + len(check.edits) > grant.total_edits:
        raise Hold("Result disagreement or cumulative edit allowance exhausted")
    permit = Permits(
        policy=digest(policy.model_dump_json().encode()),
        issued=digest(current.body),
        source=digest(source),
        predecessor=current.version,
        expires=grant.expires,
        amend=True,
        recover=grant.allow_recovery,
    )
    # Explain the physical diff using the original source windows, even after rebasing.
    decision = Decision(desired, check.edits, calculation.dependencies)
    return RevisionPlan(policy, source, permit, decision, index)
