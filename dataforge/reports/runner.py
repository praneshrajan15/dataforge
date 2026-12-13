"""Customer-owned bindings. Only a locally activated revision may be scheduled."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from pydantic import Field

from dataforge.transactions.files import atomic_write_bytes

from .blob import AzureFeed
from .contract import Contract, Hold, Record, Rule, reconcile
from .publication import Permits, execute, inspect_history
from .receiver import Reader, Receiver, parse
from .stage import digest
from .watch import Revision, Watch, revision_source


class Coordination(Record):
    """A new opaque local enrollment identifier for each approved input bundle."""

    scope: UUID
    audience: UUID
    client: UUID
    origin: str = Field(pattern=r"^https://[a-z0-9-]+(?:\.[a-z0-9-]+)+$", max_length=256)


class Binding(Record):
    """Public workload identifiers only. Secrets stay in the local environment."""

    account: str
    container: str
    name: str
    client_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    permit: Permits
    coordinator: Coordination | None = None


def watch_ledger() -> Path:
    ledger = Path(os.environ["DATAFORGE_WATCH_LEDGER"])
    if not ledger.is_absolute() or not ledger.is_dir() or ledger.is_symlink():
        raise Hold("Select the existing local disclosure ledger")
    return ledger


def read_inputs(folder: Path) -> tuple[Contract, bytes, bytes]:
    """Use exactly one source, either explicit facts or a previously authorized decision."""
    policy = Contract.model_validate_json((folder / "contract.json").read_bytes())
    issued = (folder / "issued.csv").read_bytes()
    facts = folder / "source.csv"
    revision = folder / "revision.json"
    if not revision.exists():
        return policy, issued, facts.read_bytes()
    if facts.exists():
        raise Hold("Conflicting report inputs")
    w = Watch.model_validate_json((folder / "watch.json").read_bytes())
    later = Revision.model_validate_json(revision.read_bytes())
    cells = [c for c in policy.roster if c.rule is not None]
    if later.policy != w.identity or len(cells) != 1:
        raise Hold("Unbound watch or ambiguous projection")
    cell = cells[0]
    if cell.period != w.periods[-1] or cell.rule != Rule(
        source=w.series, op="replace", rounding="exact"
    ):
        raise Hold("Expected an exact replacement at the watched date")
    source = revision_source(
        w,
        watch_ledger(),
        bytes.fromhex(os.environ["DATAFORGE_WATCH_KEY"]),
        later.changes,
        now=lambda: datetime.now(UTC),
    )
    return policy, issued, source


class Runner:
    """A local capability tied to one immutable release and one configured recipient."""

    def __init__(self, folder: Path):
        self.folder = folder.resolve(strict=True)
        initial = self._identity()
        self.policy, self.issued, self.source = read_inputs(self.folder)
        self.binding = Binding.model_validate_json((self.folder / "binding.json").read_bytes())
        self.state = self.folder / ".runner"
        if self.state.is_symlink() or (self.state / self.binding.permit.policy).is_symlink():
            raise Hold("Invalid runner storage")
        self.plan = reconcile(self.policy, self.issued, self.source)
        permit = self.binding.permit
        if (self.folder / "revision.json").exists():
            w = Watch.model_validate_json((self.folder / "watch.json").read_bytes())
            if permit.expires > w.valid_until:
                raise Hold("Grant exceeds the permitted observation lifetime")
        if (
            permit.policy != digest(self.policy.model_dump_json().encode())
            or permit.source != digest(self.source)
            or permit.issued != digest(self.issued)
            or datetime.now(UTC) >= permit.expires
        ):
            raise Hold("Unapproved or expired inputs")
        self.identity = self._identity()
        if initial != self.identity:
            raise Hold("Inputs changed during enrollment")
        self.work = self.state / permit.policy

    def _identity(self) -> str:
        fields = [
            (self.folder / p).read_bytes() for p in ["binding.json", "issued.csv", "contract.json"]
        ]
        if (self.folder / "revision.json").exists():
            if (self.folder / "source.csv").exists():
                raise Hold("Conflicting sources")
            watch = (self.folder / "watch.json").read_bytes()
            w = Watch.model_validate_json(watch)
            seal = watch_ledger() / (w.group + ".json")
            fields.extend(
                [
                    watch,
                    (self.folder / "revision.json").read_bytes(),
                    seal.read_bytes() if seal.exists() else b"",
                    os.environ["DATAFORGE_WATCH_KEY"].encode(),
                    str(watch_ledger()).encode(),
                ]
            )
        else:
            fields.append((self.folder / "source.csv").read_bytes())
        fields.extend(
            os.environ[v].encode() for v in ["DATAFORGE_IMPORT_DSN", "DATAFORGE_READ_DSN"]
        )
        return digest("".join(digest(f) for f in fields).encode())

    def _binding(self) -> AzureFeed:
        b = self.binding
        return AzureFeed(b.account, b.container, b.name, b.client_id)

    def _reader(self) -> Reader:
        return Reader(os.environ["DATAFORGE_READ_DSN"])

    def connect(self) -> dict[str, object]:
        """Check both ends and enrollment identity before allowing activation."""
        storage = self._binding()
        original = storage.get(self.binding.permit.predecessor)
        permit = self.binding.permit
        target = storage.current()
        if original.body != self.issued or original.version != permit.predecessor:
            raise Hold("Unapproved predecessor")
        if permit.import_version:
            if (
                permit.amend
                or permit.recover
                or permit.import_version != target.version
                or permit.import_digest != digest(target.body)
                or parse(target.body) != self.plan.values
            ):
                raise Hold("Invalid import binding")
        elif original != target or permit.import_digest is not None:
            raise Hold("Feed is no longer the approved version")
        observation = self._reader().read(self.policy.feed)
        if not observation.matches(original.version, parse(self.issued)):
            raise Hold("Before image differs at reader")
        self.state.mkdir(mode=0o700, exist_ok=True)
        if (self.state / "active").exists():
            raise Hold("Deactivate before re-enrollment")
        if self.binding.coordinator:
            seal = self.state / str(self.binding.coordinator.scope)
            if seal.exists() and seal.read_text() != self.identity:
                raise Hold("Use a fresh enrollment for changed inputs")
            atomic_write_bytes(seal, self.identity.encode())
        atomic_write_bytes(self.state / "connected", self.identity.encode())
        return {"mode": "shadow", "feed": self.policy.feed, "identity": self.identity}

    def activate(self, confirm: str) -> None:
        """Bind explicit local approval to the exact reviewed inputs and connections."""
        if (
            not (self.binding.permit.amend or self.binding.permit.import_version)
            or self.identity != confirm
            or (self.state / "connected").read_text() != confirm
            or self._identity() != confirm
        ):
            raise Hold("Confirm the connected identity and grant")
        atomic_write_bytes(self.state / "active", confirm.encode())

    def connected(self) -> bool:
        try:
            return (
                self.state / "connected"
            ).read_text() == self.identity == self._identity() and datetime.now(
                UTC
            ) < self.binding.permit.expires
        except (KeyError, OSError, ValueError):
            return False

    def enabled(self) -> bool:
        """Revocation, local policy drift or endpoint drift invalidate activation."""
        try:
            return (self.state / "active").read_text() == self.identity and self.connected()
        except (KeyError, OSError):
            return False

    def run(self, *, recover: bool = False, authorized: Callable[[], bool] | None = None) -> str:
        """Resume the one allowed operation. A coordinator can only narrow access."""
        if not self.enabled():
            raise Hold("Shadow mode or grant changed")
        if self.binding.coordinator and authorized is None:
            raise Hold("Coordinated runner requires a live authority check")

        def active() -> bool:
            return self.enabled() and (authorized is None or authorized())

        return execute(
            self.work,
            self.policy,
            self.source,
            self._binding(),
            Receiver(os.environ["DATAFORGE_IMPORT_DSN"]),
            self._reader(),
            self.binding.permit,
            active=active,
            recover=recover,
        )

    def verify(self) -> str:
        """Re-open both surfaces without modifying either one."""
        storage = self._binding()
        live = storage.current()
        history = inspect_history(self.work)
        revision = history[-1] if history else {}
        state = revision.get("state", "shadow")
        if state not in ("recovered", "delivered", "replayed", "shadow"):
            return "unresolved"
        target = self.plan.values if state in ("delivered", "replayed") else parse(self.issued)
        if (
            live.version != revision.get("version", self.binding.permit.predecessor)
            or parse(live.body) != target
            or not self._reader().read(self.policy.feed).matches(live.version, target)
            or storage.current() != live
        ):
            return "drift"
        return state
