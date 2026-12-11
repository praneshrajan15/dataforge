"""Operator entry point for source-authorized CSV reconciliation."""

from pathlib import Path
from typing import Annotated

import typer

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
            mode="apply" if apply else "preview",
            expected_target_sha256=expect_target_sha256,
        )
    typer.echo(receipt.model_dump_json())
    if receipt.status in ("held", "unresolved"):
        raise typer.Exit(1)
