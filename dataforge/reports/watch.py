"""One customer-owned disclosure ledger for a group of overlapping histories."""

from __future__ import annotations

import hmac
from collections.abc import Callable
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from dataforge.transactions.files import atomic_write_bytes, source_path_lock

from .contract import Hold, Name, Record
from .evidence import Adjustment, RoundedWindow, assess
from .receiver import parse
from .stage import digest


class Watch(Record):
    """A steward specifies one question, eligible correction and retention deadline."""

    group: Name
    series: Name
    periods: tuple[date, ...] = Field(min_length=1, max_length=366)
    window: RoundedWindow
    changes: tuple[Adjustment, ...] = Field(min_length=1, max_length=256)
    loss: AwareDatetime
    valid_until: AwareDatetime
    budget_seconds: int = Field(ge=1, le=86400)
    public_key: str = Field(pattern="^[a-f0-9]{64}$")
    approved_threshold: int | None = None
    min_histories: int = Field(default=2, ge=1, le=367)

    @model_validator(mode="after")
    def scope(self) -> Watch:
        if (
            len(self.periods) != self.window.months
            or sorted(set(self.periods)) != list(self.periods)
            or self.loss >= self.valid_until
            or len({c.id for c in self.changes}) != len(self.changes)
        ):
            raise ValueError("Invalid scope, duplicate correction or retention interval")
        return self

    @property
    def identity(self) -> str:
        return digest(self.model_dump_json().encode())

    def message(self, body: bytes) -> bytes:
        """Signature covers scope, release policy and complete input bytes."""
        return b"dataforge.watch.v1\0" + self.identity.encode() + b"\0" + body


class Seal(Record):
    policy: str
    answer: Literal["yes", "no", "expired"]
    tag: str


class Revision(Record):
    """Full authorized replacement set of adjustments relative to the original mean."""

    policy: str = Field(pattern="^[a-f0-9]{64}$")
    changes: tuple[Adjustment, ...] = Field(min_length=1, max_length=256)


def preview(w: Watch) -> dict[str, object]:
    """No contact with private inputs. Reveal both partition sizes to the steward."""
    options = assess(w.window, w.changes, allow_question=True)
    last = w.loss - timedelta(seconds=w.budget_seconds)
    result: dict[str, object] = {"policy": w.identity, "start_before": last.isoformat()}
    if len(options.values) == 1:
        return {**result, "state": "already_decidable", "result": options.values[0]}
    t = options.threshold
    if t is None:
        raise Hold("Not a binary decision")
    n = w.window.months
    center = w.window.mean * n
    histories = [
        k
        for k in range(max(0, center - n), center + n + 1)
        if round(Fraction(k, n)) == w.window.mean
    ]
    low = sum(k <= t for k in histories)
    small = min(low, len(histories) - low)
    return {
        **result,
        "state": "permitted"
        if t == w.approved_threshold and small >= w.min_histories
        else "review",
        "question": options.question,
        "histories": [low, len(histories) - low],
    }


def decide(
    w: Watch,
    ledger: Path,
    key: bytes,
    *,
    now: Callable[[], datetime],
    fetch: Callable[[], tuple[bytes, bytes]] | None = None,
    revision: tuple[Adjustment, ...] | None = None,
) -> int:
    """Use a prior approved bit or obtain it once. Never cache a row, sum or row fingerprint."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if len(key) < 32:
        raise Hold("Missing local integrity key")
    path = ledger / (w.group + ".json")

    def sign(answer: str) -> str:
        return hmac.digest(key, (w.identity + "/" + answer).encode(), "sha256").hex()

    with source_path_lock(path):
        saved = Seal.model_validate_json(path.read_bytes()) if path.exists() else None
        if saved and (
            saved.policy != w.identity or not hmac.compare_digest(saved.tag, sign(saved.answer))
        ):
            raise Hold("Ledger conflict or further disclosure in this group")
        if now() >= w.valid_until or saved and saved.answer == "expired":
            if saved and saved.answer != "expired":
                atomic_write_bytes(
                    path,
                    Seal(policy=w.identity, answer="expired", tag=sign("expired"))
                    .model_dump_json()
                    .encode(),
                )
            raise Hold("Observation expired")
        decision = preview(w)
        possibilities = assess(w.window, w.changes)
        if revision is not None:
            # A newly authorized adjustment can only depend on what we already
            # know. Never query a second threshold, even when the source is live.
            if fetch is not None:
                raise Hold("Revisions cannot request additional disclosure")
            prior = possibilities.threshold
            constraint = (prior, saved.answer == "yes") if saved and prior is not None else None
            if constraint is not None and decision["state"] != "permitted":
                raise Hold("Observation no longer permitted")
            revised = assess(w.window, revision, evidence=constraint)
            if len(revised.values) != 1 or now() >= w.valid_until:
                raise Hold("Surviving evidence cannot resolve this revision")
            return revised.values[0]
        if decision["state"] == "already_decidable":
            return possibilities.values[0]
        threshold = possibilities.threshold
        if decision["state"] != "permitted" or threshold is None:
            raise Hold("Disclosure requires authorization")
        if saved is None:
            if fetch is None or now() + timedelta(seconds=w.budget_seconds) >= w.loss:
                raise Hold("No verified observation before safe start")
            body, signature = fetch()
            if len(body) > 8388608:
                raise Hold("Excessive source size")
            try:
                Ed25519PublicKey.from_public_bytes(bytes.fromhex(w.public_key)).verify(
                    signature, w.message(body)
                )
            except InvalidSignature as exc:
                raise Hold("Unverified observation") from exc
            rows = parse(body)
            if set(rows) != {(w.series, d.isoformat()) for d in w.periods}:
                raise Hold("Missing or unexpected observation")
            total = sum(rows.values())
            if round(Fraction(total, w.window.months)) != w.window.mean:
                raise Hold("Observation incompatible with prior release")
            answer: Literal["yes", "no"] = "yes" if total <= threshold else "no"
            saved = Seal(policy=w.identity, answer=answer, tag=sign(answer))
            if now() >= w.loss:
                raise Hold("Source authorization elapsed")
            atomic_write_bytes(path, saved.model_dump_json().encode())
        if now() >= w.valid_until:
            raise Hold("Observation expired")
        return possibilities.values[0 if saved.answer == "yes" else 1]


def revision_source(
    w: Watch,
    ledger: Path,
    key: bytes,
    revision: tuple[Adjustment, ...],
    *,
    now: Callable[[], datetime],
) -> bytes:
    """A new, reviewable input to an exact replacement rule, with no raw observations."""
    value = decide(w, ledger, key, revision=revision, now=now)
    return f"series,period,value\n{w.series},{w.periods[-1].isoformat()},{value}\n".encode()
