"""Decide whether an entire closed invoice report permits a bounded amount repair."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from dataforge.cli.emit import invoice_repair_result
from dataforge.invoice_reconciliation import (
    _DIGEST,
    InvoiceKey,
    InvoiceReconciliationReceipt,
    InvoiceSourceAuthorization,
    Mode,
    _reconcile_invoice_csv,
    _ReconciliationError,
    _sha,
    _unique_object,
)
from dataforge.invoice_report import (
    _CUTOFF,
    InvoiceReportAuthorization,
    InvoiceReportReceipt,
    _Member,
    _population,
    _read_snapshot,
    _require_distinct,
    _Snapshot,
    verify_invoice_report,
)


class _Repair(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["invoice_report_repair_v1"]
    authorization_id: str = Field(min_length=1, max_length=100)
    report: str
    report_sha256: str = Field(pattern=_DIGEST)
    events: str
    events_sha256: str = Field(pattern=_DIGEST)
    allowed_keys: list[_Member]


class _Event(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: list[str] = Field(min_length=3, max_length=3)
    issuer: str
    action: Literal["issued", "revised", "voided"]
    effective_at: str


def _events_at_close(payload: bytes, report: InvoiceReportAuthorization) -> set[InvoiceKey]:
    """Replay a closed seller history. Ties and incomplete histories cannot grant authority."""
    records = TypeAdapter(list[_Event]).validate_python(
        json.loads(payload, object_pairs_hook=_unique_object)
    )
    cutoff = datetime.fromisoformat(report.cutoff)
    changes: list[tuple[datetime, InvoiceKey, str]] = []
    for event in records:
        if (
            not event.issuer.strip()
            or not all(s.strip() for s in event.key)
            or not _CUTOFF.fullmatch(event.effective_at)
            or event.effective_at.endswith("-00:00")
        ):
            raise _ReconciliationError("invalid_event", "Require named, dated issuance records.")
        instant = datetime.fromisoformat(event.effective_at)
        if event.issuer != report.issuer or instant >= cutoff:
            continue
        invoice, currency, revision = event.key
        if currency != "USD":
            raise _ReconciliationError("unsupported_currency", "Supply the seller's USD history.")
        changes.append((instant, (invoice, currency, revision), event.action))

    active: dict[str, tuple[date, InvoiceKey]] = {}
    last: dict[str, datetime] = {}
    seen: set[InvoiceKey] = set()
    for instant, key, action in sorted(changes):
        identity = key[0]
        if last.get(identity) == instant:
            raise _ReconciliationError("ambiguous_order", "Conflicting events share a time.", key)
        previous = active.get(identity)
        if action == "issued" and identity not in last:
            active[identity] = instant.astimezone(cutoff.tzinfo).date(), key
        elif action == "revised" and previous is not None and key not in seen:
            active[identity] = previous[0], key
        elif action == "voided" and previous is not None and previous[1] == key:
            del active[identity]
        else:
            raise _ReconciliationError(
                "invalid_history", "Check issuance, revision and void order.", key
            )
        seen.add(key)
        last[identity] = instant
    start = date.fromisoformat(report.period_start)
    end = date.fromisoformat(report.period_end)
    return {key for day, key in active.values() if start <= day < end}


def _private(path: Path, root: Path) -> _Snapshot:
    if path.resolve() != path or path.suffix.lower() != ".json" or not path.is_relative_to(root):
        raise _ReconciliationError("invalid_authorization", "Use a resolved private JSON path.")
    return _read_snapshot(path, "Operator evidence")


@dataclass(frozen=True)
class _Review:
    policy: InvoiceReportAuthorization
    receipt: InvoiceReportReceipt
    authorization: str
    events: str
    empty: bool

    def token(self, target: str) -> str:
        return _sha(f"invoice-report-repair-v1\n{self.authorization}\n{target}".encode())

    def delivery_token(self) -> str | None:
        if self.receipt.stage_token is None:
            return None
        return _sha(
            f"invoice-report-delivery-v1\n{self.authorization}\n{self.receipt.stage_token}".encode()
        )


def _review(
    contract: Path,
    root: Path,
    allow_path: Callable[[Path], Path] | None,
    delivery_token: str | None = None,
) -> _Review:
    auth = _private(contract, root)
    repair = _Repair.model_validate(json.loads(auth.payload, object_pairs_hook=_unique_object))
    if not repair.authorization_id.strip():
        raise _ReconciliationError("invalid_authorization", "Provide an authorization ID.")
    report = _private(Path(repair.report), root)
    events = _private(Path(repair.events), root)
    if report.digest != repair.report_sha256 or events.digest != repair.events_sha256:
        raise _ReconciliationError("evidence_changed", "Report or issuance evidence changed.")
    policy = InvoiceReportAuthorization.model_validate(
        json.loads(report.payload, object_pairs_hook=_unique_object)
    )
    policy.check_paths(root)
    if policy.scope != "full_period":
        raise _ReconciliationError("invalid_scope", "Whole-report repair requires a full period.")
    if allow_path is not None:
        for path in (policy.staged, policy.recipient):
            allow_path(Path(path))
    register = _private(Path(policy.register_path), root)
    _require_distinct(auth, report, events, register)
    if register.digest != policy.register_sha256:
        raise _ReconciliationError("evidence_changed", "The authorized register changed.")
    population = _population(policy, register.payload)
    issued = _events_at_close(events.payload, policy)
    if population != issued:
        receipt = InvoiceReportReceipt(
            status="held",
            code="issuance_mismatch",
            reason="Check the closed register against the independent issuance history.",
            missing=tuple(sorted(issued - population)),
            unexpected=tuple(sorted(population - issued)),
        )
    else:
        receipt = verify_invoice_report(policy, state_root=root)
    if receipt.status in ("ready_for_delivery", "repair_required"):
        allowed = {(item.invoice_id, item.currency, item.revision) for item in repair.allowed_keys}
        if len(allowed) != len(repair.allowed_keys) or not allowed <= population:
            raise _ReconciliationError(
                "invalid_permission", "Name each registered key at most once."
            )
        if not set(receipt.keys) <= allowed:
            raise _ReconciliationError(
                "unauthorized_amount", "At least one change lacks permission."
            )
    review = _Review(policy, receipt, auth.digest, events.digest, not population)
    if delivery_token is not None and receipt.status == "ready_for_delivery":
        if delivery_token != review.delivery_token():
            raise _ReconciliationError("staging_changed", "The report or authorization changed.")
        observed = verify_invoice_report(
            policy, state_root=root, phase="delivered", expected_stage_token=receipt.stage_token
        )
        observed_token = delivery_token if observed.status == "verified_delivery" else None
        review = _Review(
            policy,
            observed.model_copy(update={"stage_token": observed_token}),
            auth.digest,
            events.digest,
            not population,
        )
    for snapshot in (auth, report, events, register):
        snapshot.check_current()
    return review


def _held(code: str, reason: str) -> dict[str, Any]:
    return {"status": "held", "code": code, "reason": reason}


def reconcile_invoice_report(
    contract: Path,
    *,
    state_root: Path,
    emit: Callable[
        [InvoiceReconciliationReceipt, InvoiceSourceAuthorization | None], dict[str, Any]
    ] = invoice_repair_result,
    mode: Mode = "preview",
    expected_preview_token: str | None = None,
    allow_path: Callable[[Path], Path] | None = None,
    delivery_token: str | None = None,
) -> dict[str, Any]:
    """Recheck all authority at commit. Delivery is a separate observation."""
    try:
        root = state_root.resolve()
        path = contract.absolute()
        if delivery_token is not None and mode != "preview":
            return _held("invalid_mode", "Observe delivery separately from apply.")
        review = _review(path, root, allow_path, delivery_token)
        policy, stage = review.policy, review.receipt
        if delivery_token is not None:
            output = stage.model_dump(mode="json")
            if stage.status == "repair_required":
                output.update(status="held", stage_token=None)
            return output
        if stage.status not in ("ready_for_delivery", "repair_required"):
            return {**stage.model_dump(mode="json"), "status": "held"}
        if mode not in ("preview", "apply"):
            return _held("invalid_mode", "Use preview or apply.")
        assert stage.staged_sha256 is not None
        token = review.token(stage.staged_sha256)
        if mode == "apply" and (
            not expected_preview_token
            or (stage.status == "repair_required" and expected_preview_token != token)
        ):
            return _held("preview_mismatch", "Refresh the report preview before applying.")

        def recheck() -> None:
            fresh = _review(path, root, allow_path)
            if (
                fresh.authorization != review.authorization
                or fresh.receipt.status != "repair_required"
                or fresh.receipt.staged_sha256 != stage.staged_sha256
                or fresh.receipt.keys != stage.keys
            ):
                raise _ReconciliationError(
                    "evidence_changed", "Preview evidence changed before commit."
                )

        authority = InvoiceSourceAuthorization(
            version="invoice_csv_reconciliation_v1",
            authorization_id=review.authorization,
            source=policy.source,
            source_sha256=policy.source_sha256,
            target=policy.staged,
            issuer=policy.issuer,
            edition=policy.edition,
        )
        if review.empty:
            if mode == "apply":
                return _held("no_repair", "The report is already empty.")
            return {
                **stage.model_dump(mode="json"),
                "status": "confirmed",
                "stage_token": review.delivery_token(),
            }
        result = _reconcile_invoice_csv(
            authority,
            state_root=root,
            mode=mode,
            expected_target_sha256=stage.staged_sha256,
            check_report=recheck,
        )
        if result.status in ("held", "unresolved"):
            return result.model_dump(mode="json")
        if mode == "apply" and (
            result.target_sha256 is None
            or review.token(result.target_sha256) != expected_preview_token
        ):
            return _held("preview_mismatch", "The supplied token does not identify this repair.")
        if mode == "preview" and result.status == "applied":
            # The prior journal answers apply retries. This call describes the
            # current stage and has performed no new write.
            output = result.model_dump(mode="json")
            output.update(status="confirmed", code="already_matches", reason="The stage matches.")
        else:
            output = emit(result, authority)
        output.update(
            report_id=policy.report_id,
            authorization_sha256=review.authorization,
            events_sha256=review.events,
            register_sha256=policy.register_sha256,
        )
        if result.status == "ready":
            output["preview_token"] = token
        if stage.status == "ready_for_delivery":
            output.update(stage_token=review.delivery_token(), queue=stage.queue)
        return output
    except _ReconciliationError as exc:
        return _held(exc.code, str(exc))
    except (ValueError, OSError, RuntimeError, OverflowError):
        return _held(
            "invalid_evidence", "Check the private authorization, history and input files."
        )
