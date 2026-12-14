"""Source-side observation adapter. This code runs in the publisher's trust domain."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path
from uuid import UUID

from pydantic import AwareDatetime, Field

from dataforge.transactions.files import atomic_write_bytes, source_path_lock

from .contract import Hold, Name, Record
from .publication import Hash
from .receiver import parse
from .series import MAX_PACKET, ObservationPacket, decode_signed
from .stage import digest


class ReleaseMetadata(Record):
    """The publisher emits this manifest last, after its immutable release and fact snapshot."""

    stream: UUID
    issuer: Name
    feed: Name
    basis: str = Field(min_length=1, max_length=128)
    period: date
    observed: AwareDatetime
    base_version: str = Field(min_length=1, max_length=256)
    base_sha256: Hash
    facts_sha256: Hash


def _read(path: Path, limit: int = MAX_PACKET) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise Hold("Missing or redirected issuer input")
    with path.open("rb") as handle:
        body = handle.read(limit + 1)
    if len(body) > limit:
        raise Hold("Issuer input exceeds limit")
    return body


def issue(
    folder: Path, public_key: str, sign: Callable[[bytes], bytes], *, outbox: Path | None = None
) -> str:
    """Idempotent publisher hook. A signer can be backed by a customer key service."""
    destination = outbox or folder
    if outbox is not None and (
        not outbox.is_absolute()
        or not outbox.is_dir()
        or outbox.resolve() != outbox
        or folder.resolve().is_relative_to(outbox)
        or (folder / "latest.dfr").exists()
        or any((outbox / name).exists() for name in ("source.csv", "release.json", "issued.csv"))
    ):
        raise Hold("Use a dedicated observation directory")
    if any(
        (root / name).exists()
        for root in (folder, destination)
        for name in (".runner", "binding.json", "recurring.json")
    ):
        raise Hold("Run the observation hook in the separate publisher environment")
    path = destination / "latest.dfr"
    if path.is_symlink():
        raise Hold("Invalid publisher outbox")
    with source_path_lock(path):
        manifest = folder / "release.json"
        header = _read(manifest, 65536)
        release = ReleaseMetadata.model_validate_json(header)
        issued = _read(folder / "issued.csv")
        facts = _read(folder / "source.csv")
        if digest(issued) != release.base_sha256 or digest(facts) != release.facts_sha256:
            raise Hold("Mixed publisher snapshots")
        parse(issued)
        parse(facts, signed=True)
        previous = None
        supersedes: tuple[str, ...] = ()
        number = 1
        if path.exists():
            raw = _read(path)
            prior = decode_signed(raw, public_key)
            if (prior.feed, prior.issuer, prior.basis, prior.stream) != (
                release.feed,
                release.issuer,
                release.basis,
                release.stream,
            ):
                raise Hold("Issuer method or stream changed")
            previous = digest(raw)
            number = prior.number + 1
            if prior.period == release.period:
                if (prior.base_version, prior.base_sha256) != (
                    release.base_version,
                    release.base_sha256,
                ):
                    raise Hold(
                        "A revised observation must reference the original publisher edition"
                    )
                if prior.observed == release.observed and prior.facts.encode() == facts:
                    return previous
                if prior.previous:
                    supersedes = (prior.previous, *prior.supersedes)[:32]
            elif prior.period > release.period or prior.base_version == release.base_version:
                raise Hold("Out-of-order or reused publisher edition")
            if prior.observed >= release.observed:
                raise Hold("Stale or conflicting observation time")
        item = ObservationPacket(
            **release.model_dump(exclude={"facts_sha256"}),
            number=number,
            previous=previous,
            supersedes=supersedes,
            facts=facts.decode(),
        )
        message = item.message()
        envelope = sign(message) + message
        if decode_signed(envelope, public_key) != item or _read(manifest, 65536) != header:
            raise Hold("Publisher changed during signing")
        atomic_write_bytes(path, envelope)
        return digest(envelope)


def issue_with_file(folder: Path, key: Path, *, outbox: Path | None = None) -> str:
    """Use a separately mounted 32-byte Ed25519 seed for an isolated reference issuer."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not key.is_absolute() or any(
        key.resolve().is_relative_to(root.resolve()) for root in (folder, outbox or folder)
    ):
        raise Hold("Keep the signing key outside the publisher outbox")
    signing = Ed25519PrivateKey.from_private_bytes(_read(key, 32))
    return issue(folder, signing.public_key().public_bytes_raw().hex(), signing.sign, outbox=outbox)
