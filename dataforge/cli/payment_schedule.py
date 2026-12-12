"""Read a closed snapshot without granting access to a live ERP."""

from pathlib import Path

import typer

from dataforge.payment_schedule import Decision, inspect_payment_schedule, parse_snapshot


def inspect_schedule(snapshot: Path) -> None:
    """Inspect one complete INR payment schedule and emit a JSON decision in paise."""
    try:
        with snapshot.open("rb") as stream:
            evidence = parse_snapshot(stream.read(1_048_577))
        decision = inspect_payment_schedule(evidence)
    except (OSError, ValueError, RecursionError):
        decision = Decision(
            status="held",
            code="invalid_snapshot",
            reason="Supply a valid payment_schedule_v1 snapshot.",
        )
    typer.echo(decision.model_dump_json())
    if decision.status == "held":
        raise typer.Exit(1)
