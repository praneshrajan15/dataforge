"""Optional offline report worker. No cloud configuration or import-time optional deps."""

import json
from pathlib import Path

import typer

autonomous_app = typer.Typer(help="Operate an isolated synthetic reporting installation.")


def dispatch(action: str, workspace: Path, once: bool = False) -> None:
    if workspace.parent == Path("/tmp/report-lab"):
        from importlib import import_module

        run_engine = import_module("reporting_engine.cli").operate

        typer.echo(json.dumps(run_engine(action, workspace, once), sort_keys=True))
        return
    if workspace.parent == Path("/tmp/assurance") and workspace.name.startswith("inquiry"):
        from ..investigation.transport import operate as inquire

        results = inquire(workspace, action, once)
    elif workspace.parent == Path("/tmp/assurance"):
        from ..assurance.worker import operate as assure

        results = assure(workspace, action, once)
    else:
        from .worker import operate

        results = operate(workspace, action, once)

    for result in results:
        typer.echo(json.dumps(result, sort_keys=True))


@autonomous_app.command()
def understand(workspace: Path, action: str, once: bool = False) -> None:
    """Discover, follow, inspect rules, explain or review changes in a v2 lab."""
    if workspace.parent != Path("/tmp/report-lab") or action not in (
        "discover",
        "follow",
        "rules",
        "explain",
        "changes",
    ):
        raise typer.BadParameter("Use a supported v2 lab action")
    dispatch("v2-" + action, workspace, once)


@autonomous_app.command()
def propose(workspace: Path) -> None:
    """Propose a service report from a synthetic snapshot on standard input."""
    if workspace.parent != Path("/tmp/report-lab"):
        raise typer.BadParameter("Use a synthetic service workspace")
    dispatch("propose", workspace)


@autonomous_app.command()
def discover(workspace: Path) -> None:
    """Read signed material from the supplied bundle or synthetic catalog."""
    dispatch("discover", workspace)


@autonomous_app.command()
def activate(workspace: Path) -> None:
    """Pin one previously signed mandate to a disposable installation."""
    dispatch("activate", workspace)


@autonomous_app.command()
def follow(workspace: Path, once: bool = False) -> None:
    """Reconcile continuously. Use --once for a single sweep."""
    dispatch("follow", workspace, once)


@autonomous_app.command()
def status(workspace: Path) -> None:
    """List required deliveries, unresolved facts, receipts and overdue work."""
    dispatch("status", workspace)


@autonomous_app.command()
def verify(workspace: Path) -> None:
    """Compare the calendar and issued receipts to fresh consumer reads."""
    dispatch("verify", workspace)


@autonomous_app.command()
def coverage(workspace: Path) -> None:
    """Compare mandated work with independently discovered publications and receipts."""
    dispatch("coverage", workspace)


@autonomous_app.command()
def impact(workspace: Path) -> None:
    """Show the assessment of prior decisions for a synthetic assurance installation."""
    dispatch("impact", workspace)


@autonomous_app.command()
def explain(workspace: Path) -> None:
    """Show alternative allocations, dependencies and the smallest missing fact."""
    dispatch("explain", workspace)
