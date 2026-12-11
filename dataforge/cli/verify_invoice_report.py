"""Operator entry point for invoice report verification."""

from pathlib import Path
from typing import Annotated, Literal

import typer

from dataforge.invoice_report import (
    InvoiceReportAuthorization,
    InvoiceReportReceipt,
    verify_invoice_report,
)


def verify_invoice_report_command(
    contract: Path,
    state_root: Annotated[Path, typer.Option(help="Private operator state directory.")],
    phase: Annotated[
        Literal["staged", "delivered"],
        typer.Option(help="Check a staged report or read back the recipient copy."),
    ] = "staged",
    expect_stage_token: Annotated[
        str | None,
        typer.Option(help="Token returned by the successful staged check. Required for delivery."),
    ] = None,
) -> None:
    """Verify a staged or delivered USD invoice report against authorized evidence."""
    try:
        policy = InvoiceReportAuthorization.load(contract, state_root=state_root)
    except (OSError, RuntimeError, ValueError) as exc:
        receipt = InvoiceReportReceipt(
            status="unverified", code="invalid_authorization", reason=str(exc)
        )
    else:
        receipt = verify_invoice_report(
            policy,
            state_root=state_root,
            phase=phase,
            expected_stage_token=expect_stage_token,
        )
    typer.echo(receipt.model_dump_json())
    if receipt.status not in ("ready_for_delivery", "verified_delivery"):
        raise typer.Exit(1)
