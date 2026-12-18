"""Customer-side recurring report control. One explicit enrollment, many bounded releases."""

from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import AwareDatetime, Field

from dataforge.transactions.files import atomic_write_bytes, source_path_lock
from dataforge.transactions.log import snapshot_path_for

from .blob import AzureFeed
from .checkpoint import Checkpoints
from .contract import Contract, Hold, Record
from .publication import (
    Edition,
    Hash,
    VersionStore,
    confirm_catchup,
    confirm_committed,
    execute,
    inspect_history,
)
from .receiver import Key, Reader, Receiver, parse
from .series import (
    MAX_PACKET,
    Head,
    Mandate,
    ObservationPacket,
    RevisionPlan,
    advance,
    authenticate,
    compile_revision,
)
from .stage import _audit, digest


class Pending(Record):
    packet: Hash
    number: int
    observed: AwareDatetime
    index: int
    base_version: str
    base_sha256: Hash
    source: Hash
    predecessor: str
    predecessor_hash: Hash
    reader_version: str
    plan: Hash
    edits: int = Field(ge=0, le=10000)
    restoring: bool = False


class Ledger(Record):
    owner: Hash
    completed: tuple[Head, ...] = Field(default=(), max_length=10000)
    pending: Pending | None = None

    @property
    def last(self) -> Head | None:
        return self.completed[-1] if self.completed else None


class Cursor(Record):
    data: Ledger
    checksum: Hash


class Continuous:
    """A durable local feed with exactly one in-flight operation."""

    def __init__(self, folder: Path):
        self.folder = folder.resolve(strict=True)
        self.state = self.folder / ".runner"
        self.path = self.state / "series.json"
        self.identity = self._identity()
        self.policy = Contract.model_validate_json(self._file("contract.json"))
        self.binding = Mandate.model_validate_json(self._file("recurring.json"))
        self.binding.check_template(self.policy)
        self.import_dsn = os.environ["DATAFORGE_IMPORT_DSN"]
        self.read_dsn = os.environ["DATAFORGE_READ_DSN"]
        self.witness = (
            Checkpoints(self.import_dsn, self.binding.stream)
            if self.binding.witness_checkpoints
            else None
        )
        if (
            self.identity != self._identity()
            or self.state.is_symlink()
            or self.path.is_symlink()
            or self.import_dsn == self.read_dsn
            or (self.folder / "binding.json").exists()
        ):
            raise Hold("Separate the feed, identities and local state")

    def _file(self, name: str, limit: int = MAX_PACKET) -> bytes:
        path = self.folder / name
        if name == "latest.dfr" and self.binding.inbox is not None:
            inbox = Path(self.binding.inbox)
            if (
                not inbox.is_absolute()
                or not inbox.is_dir()
                or inbox.resolve() != inbox
                or inbox == self.folder
                or path.is_symlink()
                or path.exists()
            ):
                raise Hold("Use only the approved observation directory")
            path = inbox / name
        if path.is_symlink() or not path.is_file():
            raise Hold("Missing or redirected series input")
        with path.open("rb") as file:
            body = file.read(limit + 1)
        if len(body) > limit:
            raise Hold("Oversized series input")
        return body

    def _identity(self) -> str:
        documents = [self._file("recurring.json", 65536), self._file("contract.json")]
        documents.extend(
            os.environ[k].encode() for k in ("DATAFORGE_IMPORT_DSN", "DATAFORGE_READ_DSN")
        )
        return digest(("series-v1:" + "".join(map(digest, documents))).encode())

    def _storage(self) -> VersionStore:
        b = self.binding
        return AzureFeed(b.account, b.container, b.name, str(b.client_id))

    def _reader(self) -> Reader:
        return Reader(self.read_dsn)

    def _grant(self) -> bool:
        try:
            return (
                self._identity() == self.identity
                and datetime.now(UTC) < self.binding.expires
                and not self.state.is_symlink()
                and not self.path.is_symlink()
                and not (self.folder / "binding.json").exists()
            )
        except (OSError, KeyError, ValueError):
            return False

    def connected(self) -> bool:
        try:
            return (
                self._grant()
                and self._file(".runner/connected", 64) == self.identity.encode()
                and self.path.is_file()
            )
        except (OSError, ValueError):
            return False

    def enabled(self) -> bool:
        try:
            return self.connected() and self._file(".runner/active", 64) == self.identity.encode()
        except (OSError, ValueError):
            return False

    def _cursor(self, name: str = "series.json") -> Cursor:
        saved = Cursor.model_validate_json(self._file(f".runner/{name}", 16 * 1024 * 1024))
        data = saved.data
        if data.owner != self.identity or digest(data.model_dump_json().encode()) != saved.checksum:
            raise Hold("Damaged checkpoint or changed standing mandate")
        spent = 0
        previous = 0
        for h in data.completed:
            spent += h.edits
            if (
                not 1 <= h.number - previous <= 1 + self.binding.max_superseded
                or h.number > self.binding.max_releases
                or spent != h.spent
                or spent > self.binding.total_edits
            ):
                raise Hold("Invalid cumulative history")
            previous = h.number
        return saved

    def _load(self) -> Ledger:
        saved = self._cursor()
        if self.witness and self.witness.latest() != saved.checksum:
            raise Hold("Local and subscriber checkpoints disagree")
        return saved.data

    def _save(self, data: Ledger) -> None:
        saved = Cursor(data=data, checksum=digest(data.model_dump_json().encode()))
        payload = saved.model_dump_json().encode()
        if len(payload) > 16 * 1024 * 1024:
            raise Hold("Checkpoint exceeds the local size limit")
        if self.witness:
            previous = self._cursor().checksum if self.path.exists() else None
            if previous != self.witness.latest():
                raise Hold("Local and subscriber checkpoints disagree")
            staged = self.state / "next.json"
            if staged.is_symlink():
                raise Hold("Invalid checkpoint staging path")
            atomic_write_bytes(staged, payload)
            self.witness.append(previous, saved.checksum)
        atomic_write_bytes(self.path, payload)

    def reconcile_checkpoint(self) -> None:
        """Finish only a committed local checkpoint. No external write or activation."""
        if not self.witness or not self._grant() or not self.state.is_dir():
            raise Hold("Require an existing witnessed stream")
        with source_path_lock(self.path), self.witness.exclusive():
            staged = self._cursor("next.json")
            if staged.checksum != self.witness.latest():
                raise Hold("Missing the exact committed checkpoint")
            atomic_write_bytes(self.path, staged.model_dump_json().encode())

    def _packet(self) -> tuple[ObservationPacket, str]:
        raw = self._file("latest.dfr")
        return authenticate(raw, self.binding, self.policy), digest(raw)

    def _before(
        self, storage: VersionStore, p: ObservationPacket, ledger: Ledger, index: int
    ) -> tuple[Edition, Edition]:
        base = storage.get(p.base_version)
        last = ledger.last
        if last and last.index == index:
            before = storage.get(last.version)
            if before.version != last.version or digest(before.body) != last.sha256:
                raise Hold("Cannot verify the previous delivery")
        else:
            before = base
        return base, before

    def _plan(
        self, storage: VersionStore, p: ObservationPacket, packet: str, ledger: Ledger
    ) -> tuple[RevisionPlan, Pending]:
        last = ledger.last
        index = advance(self.binding, p, last, datetime.now(UTC))
        base, before = self._before(storage, p, ledger, index)
        plan = compile_revision(
            self.binding, self.policy, p, index, base, before, last.spent if last else 0
        )
        if ledger.pending:
            parent = ledger.pending.reader_version
        else:
            if storage.current() != before:
                raise Hold("Competing publisher version")
            view = self._reader().read(self.policy.feed)
            parent = before.version
            if not view.matches(before.version, parse(before.body)):
                if not last or last.index == index:
                    raise Hold("Consumer no longer matches the last verified delivery")
                prior = storage.get(last.version)
                if (
                    prior.version != last.version
                    or digest(prior.body) != last.sha256
                    or not view.matches(last.version, parse(prior.body))
                ):
                    raise Hold("Unrecognized consumer version")
                parent = last.version
        if parent != before.version and (not last or parent != last.version or last.index == index):
            raise Hold("Unapproved subscription predecessor")
        pending = Pending(
            packet=packet,
            number=p.number,
            observed=p.observed,
            index=index,
            base_version=p.base_version,
            base_sha256=p.base_sha256,
            source=plan.permit.source,
            predecessor=before.version,
            predecessor_hash=digest(before.body),
            reader_version=parent,
            plan=plan.permit.policy,
            edits=plan.edits,
        )
        if ledger.pending and ledger.pending != pending:
            raise Hold("Finish the in-flight operation with its original signed packet")
        return plan, pending

    def _settle(self, data: Ledger, storage: VersionStore, active: Callable[[], bool]) -> Ledger:
        """A newer source cannot authorize replaying a superseded operation."""
        item = data.pending
        if not item or item.restoring:
            raise Hold("Finish the pending edition with its original packet")
        if not item.edits and (
            not data.last
            or item.reader_version != data.last.version
            or item.index != data.last.index + 1
            or item.base_version != item.predecessor
            or item.base_sha256 != item.predecessor_hash
        ):
            raise Hold("No subscriber catch-up to reconcile")
        confirm = confirm_committed if item.edits else confirm_catchup
        live = confirm(
            self.state / "cycles" / item.packet,
            self.policy.feed,
            storage,
            Receiver(self.import_dsn),
            self._reader(),
            policy=item.plan,
            source=item.source,
            base=item.predecessor,
            issued=item.predecessor_hash,
            parent=item.reader_version,
            active=active,
        )
        head = Head(
            number=item.number,
            observed=item.observed,
            index=item.index,
            packet=item.packet,
            base_version=item.base_version,
            base_sha256=item.base_sha256,
            version=live.version,
            sha256=digest(live.body),
            result="delivered" if item.edits else "replayed",
            edits=item.edits,
            spent=(data.last.spent if data.last else 0) + item.edits,
            shared_predecessor=item.reader_version == item.predecessor,
        )
        settled = Ledger(owner=self.identity, completed=(*data.completed, head))
        self._save(settled)
        return settled

    def _initial_or_saved(self) -> Ledger:
        if self.path.exists():
            return self._load()
        if self.witness and self.witness.latest() is not None:
            raise Hold("This stream already has a subscriber checkpoint")
        if any(
            (self.state / name).exists()
            for name in ("active", "connected", "cycles", "reservations.json")
        ):
            raise Hold("Cannot initialize over existing state")
        return Ledger(owner=self.identity)

    def _withdrawn(
        self, storage: VersionStore, ledger: Ledger, plan: RevisionPlan, intent: Pending
    ) -> list[Key]:
        """A fresh observation cannot silently undo a local recovery, even in a later window."""
        recovered = [h for h in ledger.completed if h.result == "recovered"]
        if not recovered:
            return []
        targets = {k: new for k, (_, new) in plan.decision.edits.items()}
        if intent.reader_version != intent.predecessor:
            subscriber = storage.get(intent.reader_version)
            if not ledger.last or digest(subscriber.body) != ledger.last.sha256:
                raise Hold("Unverified subscriber predecessor")
            prior = parse(subscriber.body)
            targets.update({k: v for k, v in plan.decision.values.items() if prior.get(k) != v})
        if not targets:
            return []
        conflicts: set[Key] = set()
        for head in recovered:
            history = inspect_history(self.state / "cycles" / head.packet)
            delivered = next((row for row in history if row["state"] == "delivered"), None)
            if (
                not delivered
                or history[-1]["state"] != "recovered"
                or history[-1]["version"] != head.version
                or history[0]["issued"] != head.sha256
            ):
                raise Hold("Missing verified recovery history")
            # The existing local transaction already contains both images. Do not
            # extend publisher retention or copy raw values into a second ledger.
            first = history[0]
            directory = self.state / "cycles" / head.packet / first["job"]
            _audit(directory, first["txn"])
            candidate = directory / "candidate.csv"
            withdrawn = candidate.read_bytes()
            restored = snapshot_path_for(candidate, first["txn"]).read_bytes()
            if digest(withdrawn) != first["after"] or digest(restored) != head.sha256:
                raise Hold("Cannot verify withdrawn values")
            old, new = parse(withdrawn), parse(restored)
            conflicts.update(k for k, v in targets.items() if old.get(k) == v and new.get(k) != v)
        marker = f".runner/cycles/{intent.packet}/reinstate"
        if conflicts and (self.folder / marker).exists():
            if self._file(marker, 64) != self.identity.encode():
                raise Hold("Invalid reinstatement approval")
            return []
        return sorted(conflicts)

    def allow_reinstatement(self, confirm: str) -> None:
        """Authorize only the locally previewed exception. Every other limit still applies."""
        if not self.enabled():
            raise Hold("Activate the standing mandate first")
        with source_path_lock(self.path):
            report = self.preview()
            if not self.enabled() or not report["withdrawn"] or report["review"] != confirm:
                raise Hold("Confirm the current packet containing withdrawn values")
            work = self.state / "cycles" / confirm
            work.mkdir(mode=0o700, parents=True, exist_ok=True)
            if work.is_symlink() or (work / "reinstate").is_symlink():
                raise Hold("Invalid approval directory")
            atomic_write_bytes(work / "reinstate", self.identity.encode())

    def preview(self) -> dict[str, object]:
        """Read the same inputs as execution, without connecting, reserving or claiming work."""
        if not self._grant():
            raise Hold("Invalid grant")
        data = self._initial_or_saved()
        if data.pending:
            raise Hold("Inspect the in-flight operation before previewing a new revision")
        p, packet = self._packet()
        store = self._storage()
        scope = self.binding.model_dump(
            mode="json", exclude={"public_key", "client_id", "coordinator", "inbox"}
        )
        scope.update(
            issuer=p.issuer,
            basis=p.basis,
            max_edits=self.policy.max_edits,
            coordinated=self.binding.coordinator is not None,
        )
        last = data.last
        spent = last.spent if last else 0
        changes = []
        withdrawn: list[Key] = []
        if last and last.packet == packet:
            if not self._confirmed(store, last):
                raise Hold("Live report differs from verified head")
            action = "verified_again"
        else:
            plan, intent = self._plan(store, p, packet, data)
            withdrawn = self._withdrawn(store, data, plan, intent)
            action = (
                "publish_and_import"
                if plan.edits
                else ("import_only" if intent.reader_version != intent.predecessor else "unchanged")
            )
            changes = [
                {"key": k, "before": old, "after": new, "depends_on": plan.decision.dependencies[k]}
                for k, (old, new) in plan.decision.edits.items()
            ]
        until = min(
            self.binding.expires, p.observed + timedelta(seconds=self.binding.max_age_seconds)
        )
        if (
            not self._grant()
            or not p.observed <= datetime.now(UTC) < until
            or self._initial_or_saved() != data
            or digest(self._file("latest.dfr")) != packet
        ):
            raise Hold("Expired or changed preview")
        return {
            "mode": "shadow",
            "feed": p.feed,
            "identity": self.identity,
            "scope": scope,
            "sequence": p.number,
            "period": p.period.isoformat(),
            "valid_until": until.isoformat(),
            "action": action,
            "evidence": {
                "issuer_signature": "verified",
                "independent_source_completeness": "unverified",
                "recipient": "report.current",
            },
            "withdrawn": withdrawn,
            "review": packet if withdrawn else None,
            "changes": changes,
            "remaining_edits_after": self.binding.total_edits - spent - len(changes),
        }

    def connect(self) -> dict[str, object]:
        """Establish the shadow preview, including issuer and consumer coverage."""
        if not self._grant() or (self.state / "active").exists():
            raise Hold("Invalid grant or already active")
        self.state.mkdir(mode=0o700, exist_ok=True)
        with source_path_lock(self.path):
            ledger = self._initial_or_saved()
            p, packet = self._packet()
            if ledger.pending and ledger.pending.restoring:
                if ledger.pending.packet != packet:
                    raise Hold("Recover against the recorded packet")
                edits = ledger.pending.edits
            elif ledger.last and ledger.last.packet == packet and not ledger.pending:
                if self.verify() not in ("delivered", "unchanged", "recovered", "replayed"):
                    raise Hold("Verify the current operation before reconnecting")
                edits = 0
            else:
                plan, _ = self._plan(self._storage(), p, packet, ledger)
                edits = plan.edits
            if not self.path.exists():
                self._save(ledger)
            atomic_write_bytes(self.state / "connected", self.identity.encode())
            return {
                "mode": "shadow",
                "identity": self.identity,
                "feed": p.feed,
                "next": p.number,
                "edits": edits,
                "allowance": self.binding.total_edits,
                "expires": self.binding.expires.isoformat(),
                "spent": ledger.last.spent if ledger.last else 0,
            }

    def activate(self, confirm: str) -> None:
        if not self.connected() or confirm != self.identity:
            raise Hold("Confirm the connected standing mandate")
        self._load()
        atomic_write_bytes(self.state / "active", confirm.encode())

    def inspect(self) -> dict[str, object]:
        data = self._cursor().data
        reserved = data.pending.edits if data.pending and not data.pending.restoring else 0
        return {
            "feed": self.policy.feed,
            "checkpoint": "local_only_unchecked" if self.witness else "local_only",
            "mode": "active" if self.enabled() else "shadow",
            "sequence": data.last.number if data.last else 0,
            "superseded": (data.last.number if data.last else 0) - len(data.completed),
            "latest": data.last.model_dump(mode="json") if data.last else None,
            "pending": data.pending.model_dump(mode="json") if data.pending else None,
            "reserved_edits": reserved,
            "remaining_edits": self.binding.total_edits
            - (data.last.spent if data.last else 0)
            - reserved,
            "remaining_releases": self.binding.max_releases
            - (data.last.number if data.last else 0),
        }

    def progress(self) -> dict[str, object]:
        """An explicit opt-in exports counts and the validity boundary only."""
        if not self.binding.share_progress:
            raise Hold("Operational detail disclosure is disabled")
        data = self._load()
        last = data.last
        reserved = data.pending.edits if data.pending and not data.pending.restoring else 0
        until = (
            min(
                self.binding.expires,
                last.observed + timedelta(seconds=self.binding.max_age_seconds),
            )
            if last
            else None
        )
        return {
            "sequence": last.number if last else 0,
            "remaining": self.binding.total_edits - (last.spent if last else 0) - reserved,
            "releases": self.binding.max_releases - (last.number if last else 0),
            "pending": bool(data.pending),
            "valid_until": until.isoformat() if until else None,
        }

    def _confirmed(self, storage: VersionStore, head: Head) -> bool:
        live = storage.current()
        return (
            live.version == head.version
            and digest(live.body) == head.sha256
            and self._reader().read(self.policy.feed).matches(live.version, parse(live.body))
            and storage.current() == live
        )

    def verify(self) -> str:
        if not self.connected():
            raise Hold("Disconnected or expired")
        ledger = self._load()
        if ledger.pending:
            return "unresolved"
        p, packet = self._packet()
        storage = self._storage()
        if ledger.last and ledger.last.packet == packet:
            if not self._confirmed(storage, ledger.last):
                return "drift"
            if datetime.now(UTC) >= p.observed + timedelta(seconds=self.binding.max_age_seconds):
                return "held"
            return ledger.last.result
        plan, intent = self._plan(storage, p, packet, ledger)
        if self._withdrawn(storage, ledger, plan, intent):
            return "held"
        return "unresolved" if self.enabled() else "shadow"

    def run(
        self,
        *,
        recover: bool = False,
        authorized: Callable[[], bool] | None = None,
        confirmation: str | None = None,
    ) -> str:
        """The only write path. Resume the exact reserved intent before accepting another packet."""
        if not self.enabled() or (self.binding.coordinator and authorized is None):
            raise Hold("Activation and any required lease must be current")
        with (
            source_path_lock(self.path),
            self.witness.exclusive() if self.witness else nullcontext(),
        ):
            data = self._load()
            p, packet = self._packet()

            def current() -> bool:
                try:
                    fresh = (
                        p.observed
                        <= datetime.now(UTC)
                        < p.observed + timedelta(seconds=self.binding.max_age_seconds)
                    )
                    return (
                        self.enabled()
                        and (recover or fresh)
                        and digest(self._file("latest.dfr")) == packet
                    )
                except (OSError, ValueError):
                    return False

            def active() -> bool:
                # A lease round trip can outlast the observation, grant or source.
                return current() and (authorized is None or authorized()) and current()

            if not active():
                raise Hold("Expired evidence or revoked authority")
            storage = self._storage()
            if not recover and data.pending and data.pending.packet != packet:
                data = self._settle(data, storage, active)
            last = data.last
            if recover:
                if (
                    not self.binding.allow_recovery
                    or not last
                    or last.packet != packet
                    or confirmation != packet
                    or last.result not in ("delivered", "recovered")
                    or (last.result == "delivered" and not last.shared_predecessor)
                    or data.pending
                    and not data.pending.restoring
                ):
                    raise Hold(
                        "Recovery requires the latest delivered packet and a separate confirmation"
                    )
                if last.result == "recovered":
                    if data.pending or not self._confirmed(storage, last) or not active():
                        raise Hold("Cannot confirm the previous recovery")
                    return "recovered"
                previous = Ledger(owner=self.identity, completed=data.completed[:-1])
                base, before = self._before(storage, p, previous, last.index)
                plan = compile_revision(
                    self.binding, self.policy, p, last.index, base, before, last.spent - last.edits
                )
                pending = Pending(
                    packet=packet,
                    number=p.number,
                    observed=p.observed,
                    index=last.index,
                    base_version=p.base_version,
                    base_sha256=p.base_sha256,
                    source=plan.permit.source,
                    predecessor=before.version,
                    predecessor_hash=digest(before.body),
                    reader_version=last.version,
                    plan=plan.permit.policy,
                    edits=last.edits,
                    restoring=True,
                )
                if data.pending and pending != data.pending:
                    raise Hold("Unrelated recovery")
                if not data.pending and not self._confirmed(storage, last):
                    raise Hold("The delivered revision is no longer current")
            elif last and last.packet == packet and data.pending is None:
                if not self._confirmed(storage, last) or not active():
                    raise Hold("Live report differs from verified head")
                return last.result
            else:
                plan, pending = self._plan(storage, p, packet, data)
                if self._withdrawn(storage, data, plan, pending):
                    raise Hold("Review withdrawn values with report simulate before reinstatement")
            work = self.state / "cycles" / packet
            if not data.pending:
                if not active():
                    raise Hold("Authority changed before reservation")
                self._save(data.model_copy(update={"pending": pending}))
            subscriber = None
            if not recover and pending.reader_version != pending.predecessor:
                subscriber = storage.get(pending.reader_version)
                if (
                    not last
                    or subscriber.version != last.version
                    or digest(subscriber.body) != last.sha256
                ):
                    raise Hold("Subscriber predecessor changed")
            result = execute(
                work,
                plan.contract,
                plan.source,
                storage,
                Receiver(self.import_dsn),
                self._reader(),
                plan.permit,
                active=active,
                recover=recover,
                subscriber=subscriber,
            )
            history = inspect_history(work)
            version = history[-1]["version"] if history else pending.predecessor
            live = storage.get(version)
            head = Head(
                number=p.number,
                packet=packet,
                observed=p.observed,
                index=plan.index,
                base_version=p.base_version,
                base_sha256=p.base_sha256,
                version=version,
                sha256=digest(live.body),
                result=result,
                shared_predecessor=pending.reader_version == pending.predecessor,
                edits=plan.edits,
                spent=(
                    last.spent if recover and last else (last.spent if last else 0) + plan.edits
                ),
            )
            if live.version != version or not active() or not self._confirmed(storage, head):
                raise Hold("Recipient changed before checkpoint")
            retained = data.completed[:-1] if recover else data.completed
            self._save(Ledger(owner=self.identity, completed=(*retained, head)))
            return result
