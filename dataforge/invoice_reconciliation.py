"""Reconcile one local USD invoice export under an operator's source authorization."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dataforge.approved_batch import (
    ApprovedBatch,
    ApprovedEdit,
    BatchOutcomeUnknownError,
    _execute_reconciled_csv,
    _record_path,
    inspect_csv_batch,
)
from dataforge.transactions.files import SourceLockError, atomic_write_bytes, source_path_lock

_DIGEST = r"^[0-9a-f]{64}$"
_AMOUNT = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
_KEYS = ("invoice_id", "currency", "revision")
_BASIS = "gross_total_usd_major"

InvoiceKey = tuple[str, str, str]
Mode = Literal["preview", "apply"]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"JSON repeats the {name!r} field.")
        result[name] = value
    return result


class InvoiceSourceAuthorization(BaseModel):
    """Bind an operator-designated issuer edition to one disposable invoice CSV."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    version: Literal["invoice_csv_reconciliation_v1"]
    authorization_id: str = Field(min_length=1, max_length=100)
    target: str
    source: str
    source_sha256: str = Field(pattern=_DIGEST)
    issuer: str = Field(min_length=1)
    edition: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_paths(self) -> Self:
        for name in (self.target, self.source):
            path = Path(name)
            if (
                not path.is_absolute()
                or str(path.resolve()) != name
                or path.suffix.lower() != ".csv"
            ):
                raise ValueError("Use resolved absolute paths to CSV files.")
        if self.target == self.source:
            raise ValueError("The issuer export must be separate from its target.")
        return self

    @classmethod
    def load(cls, contract_path: Path, *, state_root: Path) -> Self:
        """Load an authorization stored with the operator's local state."""
        root = state_root.resolve()
        contract_path = contract_path.resolve()
        if not contract_path.is_relative_to(root) or not contract_path.is_file():
            raise ValueError("Keep the authorization file inside the operator state directory.")
        policy = cls.model_validate(
            json.loads(contract_path.read_bytes(), object_pairs_hook=_unique_object)
        )
        source, target = Path(policy.source), Path(policy.target)
        if not source.is_relative_to(root) or target.is_relative_to(root):
            raise ValueError(
                "Keep the issuer export inside operator state and the target outside it."
            )
        return policy


class InvoiceReconciliationReceipt(BaseModel):
    """Describe the verified result or a specific reason for stopping."""

    status: Literal["ready", "confirmed", "applied", "held", "unresolved"]
    code: str
    reason: str
    keys: tuple[InvoiceKey, ...] = ()
    digest: str | None = None
    target_sha256: str | None = None
    source_sha256: str | None = None
    result_sha256: str | None = None


class _Attempt(BaseModel):
    contract_sha256: str = Field(pattern=_DIGEST)
    digest: str = Field(pattern=_DIGEST)
    keys: tuple[InvoiceKey, ...]


class _ReconciliationError(ValueError):
    def __init__(self, code: str, reason: str, key: InvoiceKey | None = None) -> None:
        super().__init__(reason)
        self.code = code
        self.key = key


def _read_source(policy: InvoiceSourceAuthorization) -> bytes:
    source = Path(policy.source)
    if source.resolve() != source or not source.is_file():
        raise _ReconciliationError("missing_source", "The authorized issuer export is unavailable.")
    target = Path(policy.target)
    if target.is_file() and target.samefile(source):
        raise _ReconciliationError(
            "invalid_target", "The invoice CSV and issuer export refer to the same file."
        )
    payload = source.read_bytes()
    if _sha(payload) != policy.source_sha256:
        raise _ReconciliationError(
            "source_changed", "The issuer export differs from the authorized digest."
        )
    return payload


def _rows(payload: bytes, required: tuple[str, ...], label: str) -> list[dict[str, str]]:
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    columns = next(reader, [])
    if len(set(columns)) != len(columns) or not set(required).issubset(columns):
        raise _ReconciliationError(
            "invalid_csv", f"{label} requires unique headers and all contract fields."
        )
    result = []
    for line in reader:
        if len(columns) != len(line):
            raise _ReconciliationError(
                "invalid_csv", f"{label} contains a record with incorrect width."
            )
        result.append(dict(zip(columns, line, strict=True)))
    return result


def _key(row: dict[str, str]) -> InvoiceKey:
    identity = row["invoice_id"], row["currency"], row["revision"]
    if any(not value.strip() for value in identity):
        raise _ReconciliationError(
            "blank_identity", "Invoice identity fields must be present.", identity
        )
    return identity


def _amount(value: str, key: InvoiceKey) -> Decimal:
    if _AMOUNT.fullmatch(value) is None:
        raise _ReconciliationError(
            "invalid_amount", "Use nonnegative USD major units with US grouping.", key
        )
    return Decimal(value.replace(",", ""))


def _issuer_amounts(
    source: bytes, *, issuer: str, edition: str
) -> dict[InvoiceKey, tuple[Decimal, str]]:
    references: dict[InvoiceKey, tuple[Decimal, str]] = {}
    fields = (*_KEYS, "amount", "issuer", "edition", "amount_basis")
    for row in _rows(source, fields, "Issuer export"):
        key = _key(row)
        if row["issuer"] != issuer or row["edition"] != edition:
            raise _ReconciliationError(
                "stale_edition", "Issuer or edition differs from its authorization.", key
            )
        if row["amount_basis"] != _BASIS:
            raise _ReconciliationError(
                "unsupported_amount_basis",
                "The issuer must supply the gross USD total in dollars.",
                key,
            )
        raw = row["amount"]
        amount = _amount(raw, key)
        if key in references:
            if amount != references[key][0]:
                raise _ReconciliationError(
                    "contradictory_source", "Issuer amounts disagree for one invoice identity.", key
                )
            raise _ReconciliationError(
                "duplicate_source", "The issuer export repeats an invoice identity.", key
            )
        references[key] = amount, raw
    return references


def _check_target_scope(row: dict[str, str], *, issuer: str, edition: str) -> None:
    for field, expected in (("issuer", issuer), ("edition", edition), ("amount_basis", _BASIS)):
        if field in row and row[field] != expected:
            raise _ReconciliationError(
                "target_scope_mismatch",
                f"The target's {field} differs from the authorized invoice scope.",
                _key(row),
            )


def _derive_edits(
    source: bytes, target_rows: list[dict[str, str]], *, issuer: str, edition: str
) -> tuple[list[ApprovedEdit], list[InvoiceKey]]:
    references = _issuer_amounts(source, issuer=issuer, edition=edition)
    invoice_currencies = {key[:2] for key in references}

    edits, changed_keys = [], []
    seen: set[InvoiceKey] = set()
    if not target_rows:
        raise _ReconciliationError("empty_target", "The invoice CSV has no records to reconcile.")
    for position, row in enumerate(target_rows):
        key = _key(row)
        if key[1] != "USD":
            raise _ReconciliationError(
                "unsupported_currency", "This authorization covers USD invoices.", key
            )
        if key in seen:
            raise _ReconciliationError(
                "duplicate_target", "The target repeats an invoice identity.", key
            )
        seen.add(key)
        reference = references.get(key)
        if reference is None:
            if key[:2] in invoice_currencies:
                raise _ReconciliationError(
                    "stale_revision", "Issuer evidence covers a different invoice revision.", key
                )
            raise _ReconciliationError(
                "missing_record", "No issuer record matches this invoice identity.", key
            )
        old = row["amount"]
        if _amount(old, key) != reference[0]:
            edits.append(
                ApprovedEdit(row=position, column="amount", old_value=old, new_value=reference[1])
            )
            changed_keys.append(key)
    return edits, changed_keys


def reconcile_invoice_csv(
    policy: InvoiceSourceAuthorization,
    *,
    state_root: Path,
    mode: Mode = "preview",
    expected_target_sha256: str | None = None,
) -> InvoiceReconciliationReceipt:
    """Use authorized evidence to reconcile an entire CSV, or hold it untouched."""
    return _reconcile_invoice_csv(
        policy, state_root=state_root, mode=mode, expected_target_sha256=expected_target_sha256
    )


def _reconcile_invoice_csv(
    policy: InvoiceSourceAuthorization,
    *,
    state_root: Path,
    mode: Mode,
    expected_target_sha256: str | None,
    check_report: Callable[[], None] | None = None,
) -> InvoiceReconciliationReceipt:
    """Share the journal and locked pre-write check with whole-report repairs."""
    target = Path(policy.target)
    digest = snapshot = None
    try:
        if mode not in ("preview", "apply"):
            raise _ReconciliationError("invalid_mode", "Use preview or apply.")
        root = state_root.resolve()
        if not Path(policy.source).is_relative_to(root) or target.is_relative_to(root):
            raise _ReconciliationError(
                "invalid_authorization",
                "Keep the issuer export inside operator state and the target outside it.",
            )
        contract_sha = _sha(policy.model_dump_json().encode())
        tracking_key = _sha(str(target).encode())
        tracking = _record_path(root, tracking_key).with_suffix(".reconciliation.json")
        with source_path_lock(tracking):
            previous = (
                _Attempt.model_validate_json(tracking.read_bytes()) if tracking.exists() else None
            )
            observed = None
            if previous and _record_path(root, previous.digest).is_file():
                digest = previous.digest
                observed = inspect_csv_batch(digest, state_root=root)
                if observed["status"] == "unresolved":
                    raise BatchOutcomeUnknownError(
                        "Check batch-status before reconciling this target again."
                    )
            if target.resolve() != target or not target.is_file():
                raise _ReconciliationError(
                    "invalid_target", "The authorized target must be the original local CSV path."
                )
            source = _read_source(policy)
            before = target.read_bytes()
            snapshot = _sha(before)
            target_rows = _rows(before, (*_KEYS, "amount"), "Invoice CSV")
            for row in target_rows:
                _check_target_scope(row, issuer=policy.issuer, edition=policy.edition)
            if previous and observed and previous.contract_sha256 == contract_sha:
                if observed["status"] == "reverted":
                    raise _ReconciliationError(
                        "authorization_reverted", "Use a fresh authorization ID after undo."
                    )
                if observed["status"] == "applied":
                    if snapshot != observed["intended_after_sha256"]:
                        raise _ReconciliationError(
                            "target_changed", "The target has changed since reconciliation."
                        )
                    if expected_target_sha256 not in (None, snapshot, observed["before_sha256"]):
                        raise _ReconciliationError(
                            "target_changed",
                            "The supplied preview does not match this reconciliation.",
                        )
                    return InvoiceReconciliationReceipt(
                        status="applied",
                        code="already_applied",
                        reason="This authorized batch was already applied.",
                        keys=previous.keys,
                        digest=digest,
                        target_sha256=observed["before_sha256"],
                        result_sha256=snapshot,
                        source_sha256=policy.source_sha256,
                    )
            digest = None
            if expected_target_sha256 is not None and snapshot != expected_target_sha256:
                raise _ReconciliationError(
                    "target_changed", "The invoice CSV changed since preview."
                )
            edits, keys = _derive_edits(
                source, target_rows, issuer=policy.issuer, edition=policy.edition
            )
            if not edits:
                return InvoiceReconciliationReceipt(
                    status="confirmed",
                    code="already_matches",
                    reason="All authorized amounts agree.",
                    target_sha256=snapshot,
                    source_sha256=policy.source_sha256,
                )
            if mode == "preview":
                return InvoiceReconciliationReceipt(
                    status="ready",
                    code="correction_available",
                    reason="The issuer supports these corrections.",
                    keys=tuple(keys),
                    target_sha256=snapshot,
                    source_sha256=policy.source_sha256,
                )

            batch = ApprovedBatch(
                backend="csv",
                target=policy.target,
                source_sha256=snapshot,
                review_id=f"invoice-source:{contract_sha}",
                edits=tuple(edits),
            )
            digest = batch.sha256()
            attempt = _Attempt(contract_sha256=contract_sha, digest=digest, keys=tuple(keys))
            atomic_write_bytes(tracking, attempt.model_dump_json().encode())

            def check_source() -> None:
                _read_source(policy)
                if check_report is not None:
                    check_report()

            status, result_sha256 = _execute_reconciled_csv(
                batch,
                state_root=root,
                source_authorization={
                    "authorization_sha256": contract_sha,
                    "source_sha256": policy.source_sha256,
                    "issuer": policy.issuer,
                    "edition": policy.edition,
                },
                check_source=check_source,
            )
            return InvoiceReconciliationReceipt(
                status="applied",
                code="already_applied" if status == "already_applied" else "corrected",
                reason="The source-authorized batch is applied.",
                keys=tuple(keys),
                digest=digest,
                target_sha256=snapshot,
                result_sha256=result_sha256,
                source_sha256=policy.source_sha256,
            )
    except BatchOutcomeUnknownError as exc:
        return InvoiceReconciliationReceipt(
            status="unresolved",
            code="interrupted",
            reason=str(exc),
            digest=digest,
        )
    except _ReconciliationError as exc:
        return InvoiceReconciliationReceipt(
            status="held",
            code=exc.code,
            reason=str(exc),
            keys=(exc.key,) if exc.key else (),
            digest=digest,
            target_sha256=snapshot,
        )
    except (OSError, ValueError, csv.Error, SourceLockError) as exc:
        return InvoiceReconciliationReceipt(
            status="held",
            code="input_or_state_error",
            reason=str(exc),
            digest=digest,
            target_sha256=snapshot,
        )
