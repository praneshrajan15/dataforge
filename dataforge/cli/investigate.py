"""Operate a version 2 inspection grant and its sealed observation record."""

from pathlib import Path

import typer

from dataforge.cli.evidence import _emit
from dataforge.evidence import chains as learning
from dataforge.evidence import forks, inquiry
from dataforge.evidence import routes as paths
from dataforge.evidence.authority import Record, fields, read, require, tick
from dataforge.evidence.strategy import validate
from dataforge.transactions.strict_json import decode

investigate_app = typer.Typer(
    help="Investigate a synthetic dispatch export under a version 2 inspection grant."
)


@investigate_app.command()
def fit_routes(comparisons: Path) -> None:
    """Compare matched terminal yields after independent synthetic continuations."""
    _emit(lambda: {"version": 4, "rules": paths.fit(decode(read(comparisons)))})


@investigate_app.command()
def fit_pairs(comparisons: Path) -> None:
    """Fit advisory rules from reviewed, matched synthetic gains over stopping."""

    def fit() -> Record:
        samples = decode(read(comparisons))
        require(isinstance(samples, list) and len(samples) <= 512, "Expected up to 512 pairs.")
        return {"version": 3, "rules": forks.fit(samples)}

    _emit(fit)


@investigate_app.command()
def profile(target: Path, grant: Path, chains: bool = False) -> None:
    """Export a structural strategy from the active predecessor chain."""
    _emit(lambda: inquiry.profile(target, grant, whole=chains))


def _rules(path: Path | None, chains: bool, pairs: bool = False, routes: bool = False) -> Record:
    if routes:
        require(not chains and not pairs, "Choose only one profile version.")
        if path is None:
            return {"route_rules": []}
    if pairs:
        require(not chains and path is not None, "Use --pairs with a version 3 profile only.")
    if path is None:
        return {"chain_rules": []} if chains else {}
    package = decode(read(path))
    fields(package, "version rules")
    version = tick(package["version"])
    if routes:
        require(version == 4, "Expected a route profile.")
        return {"route_rules": paths.validate(package["rules"])}
    if pairs:
        require(version == 3, "Expected a pair profile.")
        return {"pair_rules": forks.validate(package["rules"])}
    if chains:
        require(version == 2, "Expected a chain profile.")
        return {"chain_rules": learning.validate(package["rules"])}
    require(version == 1, "Expected a page profile.")
    return {"profile": validate(package["rules"])}


@investigate_app.command()
def collect(
    target: Path,
    grant: Path,
    sources: Path,
    profile: Path | None = None,
    chains: bool = False,
    routes: bool = typer.Option(False, "--routes", help="Experimental terminal yield planning."),
    pairs: bool = typer.Option(False, "--pairs", help="Experimental paired last-request advice."),
) -> None:
    """Spend the permitted inspection allowance without changing the export."""
    _emit(lambda: inquiry.collect(target, grant, sources, **_rules(profile, chains, pairs, routes)))


@investigate_app.command()
def verify(target: Path, grant: Path, sources: Path) -> None:
    """Replay the sealed record without another request."""
    _emit(lambda: inquiry.replay(target, grant, sources))


@investigate_app.command()
def apply(target: Path, grant: Path, sources: Path, digest: str) -> None:
    """Recheck the sealed plan before replacing the target."""
    _emit(lambda: inquiry.apply(target, grant, sources, digest))


@investigate_app.command()
def run(
    target: Path,
    grant: Path,
    sources: Path,
    profile: Path | None = None,
    chains: bool = False,
    routes: bool = typer.Option(False, "--routes", help="Experimental terminal yield planning."),
    pairs: bool = typer.Option(False, "--pairs", help="Experimental paired last-request advice."),
) -> None:
    """Investigate and apply supported edits under standing authority."""
    _emit(lambda: inquiry.process(target, grant, sources, **_rules(profile, chains, pairs, routes)))
