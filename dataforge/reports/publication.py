"""Coordinate one authorized revision and its reversal across two commit boundaries."""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Protocol

from pydantic import AwareDatetime, Field

from dataforge.transactions.files import atomic_write_bytes, source_path_lock
from dataforge.transactions.log import load_transaction, transaction_log_path_for

from .contract import Contract, Hold, Record, reconcile
from .receiver import Reader, Receiver, Release, parse
from .stage import _audit, digest, stage

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Permits(Record):
    """Must come from the local steward. Default to review only."""

    policy: Hash
    issued: Hash
    source: Hash
    predecessor: str = Field(min_length=1, max_length=256)
    expires: AwareDatetime
    amend: bool = False
    recover: bool = False
    import_version: str | None = Field(default=None, min_length=1, max_length=256)
    import_digest: Hash | None = None


@dataclass(frozen=True)
class Edition:
    version: str
    etag: str
    operation: str | None
    body: bytes


class VersionStore(Protocol):
    """Adapter must condition on prior ETag and preserve retrievable versions."""

    def current(self) -> Edition: ...
    def get(self, version: str) -> Edition: ...
    def replace(self, prior: Edition, operation: str, body: bytes) -> None: ...


def _encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def inspect_history(work: Path) -> list[dict[str, str]]:
    """Check local event chaining before any use of prior state."""
    path = work / "history.json"
    if not path.exists():
        return []
    records = json.loads(path.read_bytes())
    if not isinstance(records, list) or not records:
        raise Hold("Empty operation history")
    head = ""
    next_states = {
        "start": ("prepared", "replaying"),
        "prepared": ("publishing",),
        "publishing": ("importing",),
        "importing": ("delivered",),
        "delivered": ("restoring",),
        "restoring": ("restoring_reader",),
        "restoring_reader": ("recovered",),
        "replaying": ("replayed",),
    }
    state = "start"
    for row in records:
        if (
            not isinstance(row, dict)
            or not all(isinstance(v, str) for v in row.values())
            or row.get("state") not in next_states.get(state, ())
            or (row["state"] == "prepared" and not re.fullmatch("[0-9a-f]{32}", row.get("job", "")))
            or row.get("parent") != head
            or row.get("hash") != digest(_encoded({k: v for k, v in row.items() if k != "hash"}))
        ):
            raise Hold("Damaged operation history")
        head = row["hash"]
        state = row["state"]
    return records


def _record(path: Path, history: list[dict[str, str]], state: str, **data: str) -> None:
    row = {
        "state": state,
        "time": datetime.now(UTC).isoformat(),
        "parent": history[-1]["hash"] if history else "",
        **data,
    }
    row["hash"] = digest(_encoded(row))
    history.append(row)
    atomic_write_bytes(path, _encoded(history))


def _catchup_operation(policy: str, source: str, parent: str, version: str) -> str:
    return "catchup-" + digest(_encoded([policy, source, parent, version]))


def confirm_catchup(
    work: Path,
    feed: str,
    storage: VersionStore,
    importer: Receiver,
    reader: Reader,
    *,
    policy: str,
    source: str,
    base: str,
    issued: str,
    parent: str,
    active: Callable[[], bool],
) -> Edition:
    """Confirm a prior subscriber-only commit without replaying its superseded input."""
    path = work / "history.json"
    operation = _catchup_operation(policy, source, parent, base)
    with source_path_lock(path):
        history = inspect_history(work)
        if (
            parent == base
            or not history
            or history[0]["state"] != "replaying"
            or any(
                row.get("operation") != operation or row.get("version") != base for row in history
            )
        ):
            raise Hold("Missing or conflicting subscriber catch-up record")
        live = storage.current()
        if (
            live.version != base
            or digest(live.body) != issued
            or storage.get(base) != live
            or not importer.committed(Release(feed, base, operation, parent, live.body))
            or not reader.read(feed).matches(base, parse(live.body))
            or storage.current() != live
            or not active()
        ):
            raise Hold("Unconfirmed interrupted subscriber catch-up")
        if history[-1]["state"] == "replaying":
            _record(path, history, "replayed", version=base, operation=operation)
        return live


def confirm_committed(
    work: Path,
    feed: str,
    storage: VersionStore,
    importer: Receiver,
    reader: Reader,
    *,
    policy: str,
    source: str,
    base: str,
    issued: str,
    parent: str,
    active: Callable[[], bool],
) -> Edition:
    """Close a lost acknowledgment using only durable proof. No storage or database writes."""
    path = work / "history.json"
    with source_path_lock(path):
        history = inspect_history(work)
        if not history or history[-1]["state"] not in ("importing", "delivered"):
            raise Hold("No completed delivery to reconcile")
        first, last = history[0], history[-1]
        if any(
            first[k] != v
            for k, v in {
                "policy": policy,
                "source": source,
                "base": base,
                "issued": issued,
                "subscriber": parent,
            }.items()
        ):
            raise Hold("Wrong pending delivery")
        job = first["job"]
        candidate = work / job / "candidate.csv"
        _audit(work / job, first["txn"])
        txn = load_transaction(transaction_log_path_for(candidate, first["txn"]))
        live = storage.current()
        if (
            not txn.applied
            or txn.reverted_at
            or txn.source_sha256 != issued
            or txn.post_sha256 != first["after"]
            or digest(live.body) != first["after"]
            or live.body != candidate.read_bytes()
            or live.operation != job
            or last["operation"] != job
            or live.version != last["version"]
            or storage.get(live.version) != live
            or not importer.committed(Release(feed, live.version, job, parent, live.body))
            or not reader.read(feed).matches(live.version, parse(live.body))
            or storage.current() != live
            or not active()
        ):
            raise Hold("Unconfirmed interrupted delivery")
        if last["state"] == "importing":
            _record(path, history, "delivered", version=live.version, operation=job)
        return live


def execute(
    work: Path,
    policy: Contract,
    source: bytes,
    storage: VersionStore,
    importer: Receiver,
    reader: Reader,
    permit: Permits,
    *,
    active: Callable[[], bool],
    recover: bool = False,
    subscriber: Edition | None = None,
) -> str:
    """Serialize a revision locally. Resume only effects attributable to this intent."""

    def check() -> None:
        if (
            not active()
            or datetime.now(UTC) >= permit.expires
            or not (permit.recover if recover else permit.amend or permit.import_version)
        ):
            raise Hold("Publication authority unavailable")

    def promote(edition: Edition, operation: str, predecessor: str) -> None:
        def guard() -> None:
            if storage.current() != edition:
                raise Hold("Publisher changed while staging subscriber data")
            check()

        guard()
        importer.promote(
            Release(
                policy.feed,
                edition.version,
                operation,
                predecessor,
                edition.body,
                before_commit=guard,
            )
        )

    check()
    if permit.policy != digest(policy.model_dump_json().encode()) or permit.source != digest(
        source
    ):
        raise Hold("Unapproved evidence or policy")
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = work / "history.json"
    with source_path_lock(path):
        check()
        history = inspect_history(work)

        def record(state: str, **data: str) -> None:
            _record(path, history, state, **data)

        before = storage.get(permit.predecessor)
        if before.version != permit.predecessor or digest(before.body) != permit.issued:
            raise Hold("Cannot verify original version")
        plan = reconcile(policy, before.body, source)
        current = storage.current()
        parent = subscriber or before
        if subscriber is not None:
            if (
                recover
                or permit.import_version
                or permit.import_digest
                or parent.version == before.version
                or storage.get(parent.version) != parent
            ):
                raise Hold("Invalid earlier subscriber edition")
            if not plan.edits:
                # The publisher has already supplied the complete right answer.
                # Repair only the subscriber. Never rewrite the publisher's version.
                operation = _catchup_operation(
                    permit.policy, permit.source, parent.version, before.version
                )
                if current != before:
                    raise Hold("Publisher advanced before subscriber catch-up")
                if not history:
                    if not reader.read(policy.feed).matches(parent.version, parse(parent.body)):
                        raise Hold("Consumer changed before catch-up")
                    record("replaying", version=current.version, operation=operation)
                if (
                    history[-1]["state"] not in ("replaying", "replayed")
                    or history[-1]["operation"] != operation
                    or history[-1]["version"] != before.version
                ):
                    raise Hold("Conflicting subscriber catch-up")
                if history[-1]["state"] == "replaying":
                    promote(current, operation, parent.version)
                check()
                if (
                    not reader.read(policy.feed).matches(current.version, plan.values)
                    or storage.current() != current
                ):
                    raise Hold("Unverified subscriber catch-up")
                if history[-1]["state"] != "replayed":
                    record("replayed", version=current.version, operation=operation)
                return "replayed"
        if permit.import_version is not None or permit.import_digest is not None:
            # An import grant confers no Blob write or restore authority. The exact
            # successor must already be published and independently authorized.
            if (
                recover
                or permit.amend
                or permit.recover
                or current.version == before.version
                or current.version != permit.import_version
                or digest(current.body) != permit.import_digest
                or storage.get(current.version) != current
                or parse(current.body) != plan.values
                or list(parse(current.body)) != list(parse(before.body))
            ):
                raise Hold("Unapproved import target")
            operation = "import-" + digest(permit.model_dump_json().encode())
            actual = reader.read(policy.feed)
            if not history:
                if actual.matches(current.version, plan.values):
                    return "unchanged"
                if not actual.matches(before.version, parse(before.body)):
                    raise Hold("Unexpected consumer predecessor")
                record("replaying", version=current.version, operation=operation)
            last = history[-1]
            if (
                last["state"] not in ("replaying", "replayed")
                or last["version"] != current.version
                or last["operation"] != operation
            ):
                raise Hold("Grant or import changed")
            if last["state"] == "replaying":
                promote(current, operation, before.version)
            check()
            if (
                not reader.read(policy.feed).matches(current.version, plan.values)
                or storage.current() != current
            ):
                raise Hold("Import still unresolved")
            if last["state"] == "replaying":
                record("replayed", version=current.version, operation=operation)
            return "replayed"
        if not history:
            if recover or current != before:
                raise Hold("Unexpected starting edition")
            if not plan.edits:
                if reader.read(policy.feed).matches(before.version, plan.values):
                    return "unchanged"
                raise Hold("Consumer needs a separate import authorization")
            check()
            job = secrets.token_hex(16)
            prepared = stage(work / job, policy, before.body, source)
            atomic_write_bytes(work / job / "receipt.json", _encoded(prepared.attestation))
            record(
                "prepared",
                job=job,
                txn=prepared.txn,
                after=digest(prepared.body),
                subscriber=parent.version,
                base=before.version,
                policy=permit.policy,
                source=permit.source,
                issued=permit.issued,
            )
        first = history[0]
        if first["state"] != "prepared":
            raise Hold("Incompatible prior operation")
        if not recover and first.get("subscriber", before.version) != parent.version:
            raise Hold("Consumer predecessor changed")
        if any(
            first[k] != v
            for k, v in {
                "policy": permit.policy,
                "base": before.version,
                "source": permit.source,
                "issued": permit.issued,
            }.items()
        ):
            raise Hold("Operation is bound to a different approval")
        job = first["job"]
        candidate = work / job / "candidate.csv"
        _audit(work / job, first["txn"])
        txn = load_transaction(transaction_log_path_for(candidate, first["txn"]))
        staged = candidate.read_bytes()
        if (
            not txn.applied
            or txn.reverted_at
            or txn.source_sha256 != permit.issued
            or txn.post_sha256 != first["after"]
            or digest(staged) != first["after"]
            or parse(staged) != plan.values
        ):
            raise Hold("Candidate changed")
        if recover:
            delivered = next((row for row in history if row["state"] == "delivered"), None)
            if not delivered:
                raise Hold("Reconcile delivery before recovery")
            prior = storage.get(delivered["version"])
            if prior.operation != job or prior.body != staged:
                raise Hold("Wrong recovery predecessor")
            operation = job + "-restore"
            pending, importing, done = "restoring", "restoring_reader", "recovered"
            ready = "delivered"
            payload = before.body
        else:
            prior = before
            operation = job
            pending, importing, done = "publishing", "importing", "delivered"
            ready = "prepared"
            payload = staged
        state = history[-1]["state"]
        reader_before = prior if recover else parent
        if state == ready:
            if current != prior or not reader.read(policy.feed).matches(
                reader_before.version, parse(reader_before.body)
            ):
                raise Hold("Check concurrent publication or stale receiver")
            record(pending, operation=operation, etag=prior.etag)
            state = pending
        if state == pending:
            if current == prior:
                check()
                if not reader.read(policy.feed).matches(
                    reader_before.version, parse(reader_before.body)
                ):
                    raise Hold("Consumer changed after preparation")
                check()
                storage.replace(prior, operation, payload)
                current = storage.current()
            if (
                current.operation != operation
                or current.body != payload
                or current.version == prior.version
            ):
                raise Hold("Unattributed change, reconcile before retry")
            if storage.get(current.version) != current:
                raise Hold("Published version cannot be reopened")
            record(importing, version=current.version, operation=operation)
            state = importing
        if (
            state not in (importing, done)
            or current.version != history[-1]["version"]
            or current.body != payload
            or current.operation != operation
        ):
            raise Hold("Newer edition or incompatible operation")
        if state == importing:
            promote(current, operation, reader_before.version)
        check()
        if (
            not reader.read(policy.feed).matches(current.version, parse(payload))
            or storage.current() != current
        ):
            raise Hold("Delivery is unresolved")
        if state != done:
            record(done, version=current.version, operation=operation)
        return done
