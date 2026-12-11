"""Check an owner-authorized invoice population and observe its delivered CSV."""

from __future__ import annotations

import csv
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dataforge.invoice_reconciliation import (
    _DIGEST,
    _KEYS,
    InvoiceKey,
    _amount,
    _check_target_scope,
    _issuer_amounts,
    _key,
    _ReconciliationError,
    _rows,
    _sha,
)

ReportPhase = Literal["staged", "delivered"]
ReportStatus = Literal[
    "ready_for_delivery", "verified_delivery", "held", "unverified", "repair_required"
]
_REPORT_FIELDS = (*_KEYS, "amount", "issuer", "edition", "amount_basis")
_REVIEW_THRESHOLD = Decimal("1000")
_DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_CUTOFF = re.compile(
    rf"{_DAY}T[0-9]{{2}}:[0-9]{{2}}:[0-9]{{2}}(?:\.[0-9]{{1,6}})?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"JSON repeats the {name!r} field.")
        result[name] = value
    return result


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except RuntimeError as exc:
        raise ValueError("Report paths must resolve without aliases or loops.") from exc


class _ReportScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, str_min_length=1)

    report_id: str
    issuer: str
    edition: str
    scope: Literal["full_period", "selection"]
    period_start: str
    period_end: str
    cutoff: str

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        if any(not name.strip() for name in (self.report_id, self.issuer, self.edition)):
            raise ValueError("Report, issuer, and edition names must be present.")
        if not all(re.fullmatch(_DAY, value) for value in (self.period_start, self.period_end)):
            raise ValueError("Use YYYY-MM-DD for the start and exclusive end of the period.")
        if not _CUTOFF.fullmatch(self.cutoff) or self.cutoff.endswith("-00:00"):
            raise ValueError("Use a cutoff with an explicit UTC offset.")
        start, end = date.fromisoformat(self.period_start), date.fromisoformat(self.period_end)
        if start >= end or datetime.fromisoformat(self.cutoff).date() < end:
            raise ValueError("Use a closed reporting period with a cutoff on or after its end.")
        return self

    def scope_identity(self) -> tuple[str, ...]:
        return (
            self.report_id,
            self.issuer,
            self.edition,
            self.scope,
            self.period_start,
            self.period_end,
            self.cutoff,
        )


class InvoiceReportAuthorization(_ReportScope):
    """Bind one report population and receiver to private operator evidence."""

    version: Literal["invoice_csv_report_v1"]
    amount_basis: Literal["gross_total_usd_major"]
    staged: str
    recipient: str
    source: str
    source_sha256: str = Field(pattern=_DIGEST)
    register_path: str = Field(alias="register")
    register_sha256: str = Field(pattern=_DIGEST)

    def check_paths(self, state_root: Path) -> None:
        """Keep input evidence private and all four roles on separate resolved paths."""
        root = _resolved(state_root)
        for raw, suffix, inside in (
            (self.source, ".csv", True),
            (self.register_path, ".json", True),
            (self.staged, ".csv", False),
            (self.recipient, ".csv", False),
        ):
            path = Path(raw)
            if (
                not path.is_absolute()
                or str(_resolved(path)) != raw
                or path.suffix.lower() != suffix
                or path.is_relative_to(root) != inside
            ):
                raise ValueError("Use resolved absolute paths and keep evidence in private state.")
        if Path(self.staged) == Path(self.recipient):
            raise ValueError("The receiving CSV requires a separate path.")

    @classmethod
    def load(cls, contract_path: Path, *, state_root: Path) -> Self:
        """Load an authorization supplied by the operator inside private state."""
        path = _resolved(contract_path)
        if not path.is_relative_to(_resolved(state_root)) or not path.is_file():
            raise ValueError("Keep the report authorization in private operator state.")
        policy = cls.model_validate(json.loads(path.read_bytes(), object_pairs_hook=_unique_object))
        policy.check_paths(state_root)
        return policy


class _Member(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, str_min_length=1)

    invoice_id: str
    currency: Literal["USD"]
    revision: str


class _Register(_ReportScope):
    producer: str
    closed: bool
    members: list[_Member]


class InvoiceReportReceipt(BaseModel):
    """Describe report qualification and identify the exact bytes examined."""

    status: ReportStatus
    code: str
    reason: str
    report_id: str | None = None
    cutoff: str | None = None
    observed_at: datetime | None = None
    source_sha256: str | None = None
    register_sha256: str | None = None
    staged_sha256: str | None = None
    recipient_sha256: str | None = None
    stage_token: str | None = None
    keys: tuple[InvoiceKey, ...] = ()
    missing: tuple[InvoiceKey, ...] = ()
    unexpected: tuple[InvoiceKey, ...] = ()
    queue: tuple[InvoiceKey, ...] = ()


@dataclass(frozen=True)
class _Snapshot:
    path: Path
    payload: bytes
    digest: str
    metadata: os.stat_result

    def check_current(self) -> None:
        if _resolved(self.path) != self.path or not _same_observation(
            self.metadata, self.path.stat()
        ):
            raise _ReconciliationError(
                "file_changed", "A report input changed during verification."
            )


def _same_observation(left: os.stat_result, right: os.stat_result) -> bool:
    return os.path.samestat(left, right) and (
        left.st_size,
        left.st_mtime_ns,
        left.st_ctime_ns,
    ) == (right.st_size, right.st_mtime_ns, right.st_ctime_ns)


def _read_snapshot(path: Path, label: str) -> _Snapshot:
    if _resolved(path) != path:
        raise _ReconciliationError("invalid_path", f"{label} requires its original regular file.")
    baseline = path.stat()
    if not stat.S_ISREG(baseline.st_mode):
        raise _ReconciliationError("invalid_path", f"{label} requires a regular file.")
    with path.open("rb") as stream:
        metadata = os.fstat(stream.fileno())
        # Windows can report different change times for an open descriptor and its path.
        if not os.path.samestat(baseline, metadata) or (baseline.st_size, baseline.st_mtime_ns) != (
            metadata.st_size,
            metadata.st_mtime_ns,
        ):
            raise _ReconciliationError("file_changed", f"{label} changed before readback.")
        payload = stream.read()
        if not _same_observation(metadata, os.fstat(stream.fileno())):
            raise _ReconciliationError("file_changed", f"{label} changed during readback.")
    snapshot = _Snapshot(path, payload, _sha(payload), baseline)
    snapshot.check_current()
    return snapshot


def _require_distinct(*snapshots: _Snapshot) -> None:
    identities = {(item.metadata.st_dev, item.metadata.st_ino) for item in snapshots}
    if len(identities) != len(snapshots):
        raise _ReconciliationError(
            "aliased_files", "Evidence, staging, and delivery require separate files."
        )


def _population(policy: InvoiceReportAuthorization, payload: bytes) -> set[InvoiceKey]:
    register = _Register.model_validate(json.loads(payload, object_pairs_hook=_unique_object))
    if register.scope_identity() != policy.scope_identity():
        raise _ReconciliationError(
            "register_scope_mismatch", "The register covers a different report scope."
        )
    if not register.closed or not register.producer.strip():
        raise _ReconciliationError(
            "unclosed_register", "Require a producer's register of the closed population."
        )
    population: set[InvoiceKey] = set()
    invoices: set[tuple[str, str]] = set()
    for member in register.members:
        key = _key(member.model_dump())
        if key[:2] in invoices:
            raise _ReconciliationError(
                "duplicate_member", "The register lists an invoice more than once.", key
            )
        invoices.add(key[:2])
        population.add(key)
    return population


def _report_amounts(
    policy: InvoiceReportAuthorization, payload: bytes, label: str
) -> dict[InvoiceKey, Decimal]:
    amounts: dict[InvoiceKey, Decimal] = {}
    for row in _rows(payload, _REPORT_FIELDS, label):
        key = _key(row)
        _check_target_scope(row, issuer=policy.issuer, edition=policy.edition)
        if key[1] != "USD":
            raise _ReconciliationError(
                "unsupported_currency", "The report covers USD invoices.", key
            )
        if key in amounts:
            raise _ReconciliationError(
                "duplicate_target", f"{label} repeats an invoice identity.", key
            )
        amounts[key] = _amount(row["amount"], key)
    return amounts


def _queue(amounts: dict[InvoiceKey, Decimal]) -> tuple[InvoiceKey, ...]:
    return tuple(sorted(key for key, amount in amounts.items() if amount >= _REVIEW_THRESHOLD))


def verify_invoice_report(
    policy: InvoiceReportAuthorization,
    *,
    state_root: Path,
    phase: ReportPhase = "staged",
    expected_stage_token: str | None = None,
) -> InvoiceReportReceipt:
    """Qualify a staged invoice report or verify its independently opened recipient copy."""
    staged_sha256 = recipient_sha256 = None

    def receipt(
        status: ReportStatus,
        code: str,
        reason: str,
        *,
        keys: tuple[InvoiceKey, ...] = (),
        missing: tuple[InvoiceKey, ...] = (),
        unexpected: tuple[InvoiceKey, ...] = (),
        queue: tuple[InvoiceKey, ...] = (),
        stage_token: str | None = None,
    ) -> InvoiceReportReceipt:
        return InvoiceReportReceipt(
            status=status,
            code=code,
            reason=reason,
            report_id=policy.report_id,
            cutoff=policy.cutoff,
            observed_at=datetime.now(UTC),
            source_sha256=policy.source_sha256,
            register_sha256=policy.register_sha256,
            staged_sha256=staged_sha256,
            recipient_sha256=recipient_sha256,
            stage_token=stage_token,
            keys=keys,
            missing=missing,
            unexpected=unexpected,
            queue=queue,
        )

    try:
        if phase not in ("staged", "delivered"):
            return receipt("unverified", "invalid_phase", "Select staged or delivered.")
        if phase == "delivered" and (
            expected_stage_token is None or re.fullmatch(_DIGEST, expected_stage_token) is None
        ):
            return receipt(
                "unverified", "stage_token_required", "Supply the successful staging token."
            )
        policy.check_paths(state_root)
        register = _read_snapshot(Path(policy.register_path), "Invoice register")
        source = _read_snapshot(Path(policy.source), "Issuer export")
        staged = _read_snapshot(Path(policy.staged), "Staged CSV")
        staged_sha256 = staged.digest
        _require_distinct(register, source, staged)
        if register.digest != policy.register_sha256 or source.digest != policy.source_sha256:
            return receipt(
                "held", "evidence_changed", "The evidence differs from its authorized digests."
            )

        population = _population(policy, register.payload)
        references = _issuer_amounts(source.payload, issuer=policy.issuer, edition=policy.edition)
        authorization = policy.model_dump_json(by_alias=True)
        stage_token = _sha(f"{authorization}\n{staged.digest}".encode())
        if phase == "delivered" and stage_token != expected_stage_token:
            return receipt(
                "held",
                "staging_changed",
                "The current report or authorization differs from staging.",
            )

        amounts = _report_amounts(policy, staged.payload, "Staged CSV")
        missing = tuple(sorted(population - amounts.keys()))
        unexpected = tuple(sorted(amounts.keys() - population))
        if missing or unexpected:
            return receipt(
                "held",
                "population_mismatch",
                "The staging population differs from the closed register.",
                missing=missing,
                unexpected=unexpected,
            )
        missing_amounts = tuple(sorted(population - references.keys()))
        if missing_amounts:
            return receipt(
                "unverified",
                "missing_issuer_amount",
                "The issuer export lacks supported amounts.",
                keys=missing_amounts,
            )

        differences = tuple(sorted(key for key in population if amounts[key] != references[key][0]))
        snapshots = (register, source, staged)
        if differences or phase == "staged":
            for item in snapshots:
                item.check_current()
            if differences:
                return receipt(
                    "repair_required",
                    "amount_mismatch",
                    "Reconcile these amounts and verify staging again.",
                    keys=differences,
                )
            return receipt(
                "ready_for_delivery",
                "staging_verified",
                "Staging matches the authorized report.",
                stage_token=stage_token,
                queue=_queue(amounts),
            )

        recipient = _read_snapshot(Path(policy.recipient), "Recipient CSV")
        recipient_sha256 = recipient.digest
        _require_distinct(*snapshots, recipient)
        if recipient.payload != staged.payload:
            return receipt(
                "held", "delivery_mismatch", "The recipient bytes differ from verified staging."
            )
        received_amounts = _report_amounts(policy, recipient.payload, "Recipient CSV")
        for item in (*snapshots, recipient):
            item.check_current()
        return receipt(
            "verified_delivery",
            "delivery_verified",
            "The recipient matches the authorized report.",
            stage_token=stage_token,
            queue=_queue(received_amounts),
        )
    except _ReconciliationError as exc:
        return receipt("held", exc.code, str(exc), keys=(exc.key,) if exc.key else ())
    except OSError:
        return receipt(
            "unverified", "unavailable_input", "A required report file could not be read."
        )
    except (ValueError, csv.Error):
        return receipt(
            "held", "invalid_input", "Check the authorized paths and the CSV and register schemas."
        )
