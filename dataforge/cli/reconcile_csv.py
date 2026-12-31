"""Operator entry point for source-authorized CSV reconciliation (v1 and v2)."""

import json
from pathlib import Path
from typing import Annotated

import typer

from dataforge.cli.emit import invoice_repair_result
from dataforge.invoice_evidence import (
    InvoiceEvidenceAuthorization,
    reconcile_invoice_evidence,
)
from dataforge.invoice_reconciliation import (
    InvoiceReconciliationReceipt,
    InvoiceSourceAuthorization,
    _unique_object,
    reconcile_invoice_csv,
)


def reconcile_csv(
    contract: Path,
    state_root: Annotated[Path, typer.Option(help="Private operator state directory.")],
    apply: Annotated[bool, typer.Option("--apply", help="Commit supported corrections.")] = False,
    expect_target_sha256: Annotated[
        str | None, typer.Option(help="Require the target digest returned by preview.")
    ] = None,
) -> None:
    """Reconcile a disposable invoice CSV against authorized evidence (v1 or v2)."""
    try:
        raw = json.loads(contract.resolve().read_bytes(), object_pairs_hook=_unique_object)
        version = raw.get("version") if isinstance(raw, dict) else None
    except (OSError, ValueError) as exc:
        receipt = InvoiceReconciliationReceipt(
            status="held", code="invalid_authorization", reason=str(exc)
        )
        typer.echo(json.dumps(invoice_repair_result(receipt, None)))
        raise typer.Exit(1) from exc

    if version == "invoice_evidence_v2":
        try:
            v2_policy = InvoiceEvidenceAuthorization.load(contract, state_root=state_root)
        except (OSError, ValueError) as exc:
            typer.echo(
                json.dumps(
                    {
                        "status": "held",
                        "code": "invalid_authorization",
                        "reason": str(exc),
                    }
                )
            )
            raise typer.Exit(1) from exc
        v2_receipt = reconcile_invoice_evidence(
            v2_policy,
            state_root=state_root,
            contract_path=contract,
            mode="apply" if apply else "preview",
            expected_target_sha256=expect_target_sha256,
        )
        typer.echo(v2_receipt.model_dump_json())
        if v2_receipt.status in ("held", "unresolved"):
            raise typer.Exit(1)
        return

    policy = None
    try:
        policy = InvoiceSourceAuthorization.load(contract, state_root=state_root)
    except (OSError, ValueError) as exc:
        receipt = InvoiceReconciliationReceipt(
            status="held", code="invalid_authorization", reason=str(exc)
        )
    else:
        receipt = reconcile_invoice_csv(
            policy,
            state_root=state_root,
            contract_path=contract,
            mode="apply" if apply else "preview",
            expected_target_sha256=expect_target_sha256,
        )
    typer.echo(json.dumps(invoice_repair_result(receipt, policy)))
    if receipt.status in ("held", "unresolved"):
        raise typer.Exit(1)
