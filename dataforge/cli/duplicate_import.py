"""Read-only duplicate purchase decision."""

import json
from pathlib import Path

import typer

from dataforge.duplicate_import import decide, parse


def inspect_duplicate(snapshot: Path) -> None:
    """Evaluate a bounded synthetic Actual snapshot without connecting to a budget."""
    try:
        with snapshot.open("rb") as stream:
            decision = decide(parse(stream.read(262145)))
    except (OSError, ValueError, RecursionError):
        decision = {
            "version": "actual_decision_v1",
            "decision": "hold",
            "reason": "invalid_snapshot",
            "proposal": None,
        }
    typer.echo(json.dumps(decision))
    if decision["decision"] == "hold":
        raise typer.Exit(1)
