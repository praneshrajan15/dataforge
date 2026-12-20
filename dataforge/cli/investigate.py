"""Operate a version 2 inspection grant and its sealed observation record."""

from pathlib import Path

import typer

from dataforge.cli.evidence import _emit
from dataforge.evidence import inquiry
from dataforge.evidence.authority import Record, fields, read, require, tick
from dataforge.evidence.strategy import validate
from dataforge.transactions.strict_json import decode

investigate_app = typer.Typer(
    help="Investigate a synthetic dispatch export under a version 2 inspection grant."
)


@investigate_app.command()
def profile(target: Path, grant: Path) -> None:
    """Export a structural strategy from the active predecessor chain."""
    _emit(lambda: inquiry.profile(target, grant))


def _rules(path: Path) -> list[Record]:
    package = decode(read(path))
    fields(package, "version rules")
    require(tick(package["version"]) == 1, "Unsupported profile.")
    return validate(package["rules"])


@investigate_app.command()
def collect(target: Path, grant: Path, sources: Path, profile: Path | None = None) -> None:
    """Spend the permitted inspection allowance without changing the export."""
    _emit(
        lambda: inquiry.collect(
            target, grant, sources, profile=_rules(profile) if profile else None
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
            target, grant, sources, profile=_rules(profile) if profile else None
        )
    )
