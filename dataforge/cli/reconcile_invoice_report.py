"""CLI for a complete, issuer-supported report repair."""

import json
from pathlib import Path
from typing import Annotated

import typer

from dataforge.cli.emit import invoice_repair_result
from dataforge.invoice_report_repair import reconcile_invoice_report


def reconcile_report(
    contract: Path,
    state_root: Annotated[Path, typer.Option(help="Private operator state directory.")],
    apply: Annotated[
        bool, typer.Option("--apply", help="Apply the previewed amount repairs.")
    ] = False,
    expect_preview_token: Annotated[str | None, typer.Option(help="Token from preview.")] = None,
    expect_stage_token: Annotated[
        str | None, typer.Option(help="Only check delivery of this verified stage.")
    ] = None,
) -> None:
    """Check issuance history and the entire report before changing any amount."""
    receipt = reconcile_invoice_report(
        contract,
        state_root=state_root,
        emit=invoice_repair_result,
        mode="apply" if apply else "preview",
        expected_preview_token=expect_preview_token,
        delivery_token=expect_stage_token,
    )
    typer.echo(json.dumps(receipt))
    if receipt["status"] not in {"confirmed", "ready", "applied", "verified_delivery"}:
        raise typer.Exit(1)
