"""Operate the installed, synthetic evidence workflow with JSON receipts."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import typer

from dataforge import evidence
from dataforge.evidence.authority import read
from dataforge.transactions.strict_json import decode

evidence_app = typer.Typer(help="Inspect and repair an offline dispatch CSV from signed sources.")


def _emit(operation: Callable[[], dict[str, Any]]) -> None:
    try:
        result = operation()
    except (OSError, ValueError, RuntimeError) as exc:
        result = {"status": "stopped", "reason": str(exc)}
    typer.echo(json.dumps(result, sort_keys=True, allow_nan=False, separators=(",", ":")))
    if result.get("status") in {"stopped", "unresolved", "diverged", "held"}:
        raise typer.Exit(1)


@evidence_app.command()
def plan(target: Path, grant: Path, sources: Path) -> None:
    """Inspect the current edition without modifying the export."""
    _emit(lambda: evidence.plan(target, grant, sources))


@evidence_app.command()
def run(target: Path, grant: Path, sources: Path) -> None:
    """Carry out one standing grant and return its full decision record."""
    _emit(lambda: evidence.process(target, grant, sources))


@evidence_app.command()
def verify(target: Path, grant: Path, sources: Path, proposal: Path) -> None:
    """Rebuild and compare every decision and reference from the original files."""
    _emit(lambda: evidence.verify(target, grant, sources, decode(read(proposal))))


@evidence_app.command()
def apply(target: Path, grant: Path, sources: Path, digest: str) -> None:
    """Recheck and commit the supported changes from this exact preview."""
    _emit(lambda: evidence.apply(target, grant, sources, digest))


@evidence_app.command()
def status(target: Path, txn_id: str) -> None:
    """Compare a saved receipt with current reader bytes."""
    _emit(lambda: evidence.status(target, txn_id))


@evidence_app.command()
def undo(target: Path, txn_id: str, head: str) -> None:
    """Restore the original bytes of a confirmed, unchanged version."""
    _emit(lambda: evidence.undo(target, txn_id, head))
