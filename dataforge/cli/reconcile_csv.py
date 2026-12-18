"""Operator entry point for source-authorized CSV reconciliation."""

import json
from pathlib import Path
from typing import Annotated

import typer

from dataforge.cli.emit import invoice_repair_result
from dataforge.invoice_reconciliation import (
    InvoiceReconciliationReceipt,
    InvoiceSourceAuthorization,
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
    """Reconcile a disposable USD invoice CSV against its authorized export."""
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
