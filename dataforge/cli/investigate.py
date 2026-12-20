"""Operate a version 2 inspection grant and its sealed observation record."""

from pathlib import Path

import typer

from dataforge.cli.evidence import _emit
from dataforge.evidence import inquiry
from dataforge.evidence.authority import read
from dataforge.transactions.strict_json import decode

investigate_app = typer.Typer(
    help="Investigate a synthetic dispatch export under a version 2 inspection grant."
)


@investigate_app.command()
def collect(target: Path, grant: Path, sources: Path, profile: Path | None = None) -> None:
    """Spend the permitted inspection allowance without changing the export."""
    _emit(
        lambda: inquiry.collect(
            target, grant, sources, profile=decode(read(profile)) if profile else None
        )
    )


@investigate_app.command()
def verify(target: Path, grant: Path, sources: Path) -> None:
    """Replay the sealed record without another request."""
    _emit(lambda: inquiry.replay(target, grant, sources))


@investigate_app.command()
def apply(target: Path, grant: Path, sources: Path, digest: str) -> None:
    """Recheck the sealed plan before replacing the target."""
    _emit(lambda: inquiry.apply(target, grant, sources, digest))


@investigate_app.command()
def run(target: Path, grant: Path, sources: Path, profile: Path | None = None) -> None:
    """Investigate and apply supported edits under standing authority."""
    _emit(
        lambda: inquiry.process(
            target, grant, sources, profile=decode(read(profile)) if profile else None
        )
    )
