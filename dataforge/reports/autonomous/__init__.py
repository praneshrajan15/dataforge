"""Optional offline report worker. No cloud configuration or import-time optional deps."""

import json
from pathlib import Path

import typer

autonomous_app = typer.Typer(help="Operate an isolated synthetic reporting installation.")


def dispatch(action: str, workspace: Path, once: bool = False) -> None:
    from .worker import operate

    for result in operate(workspace, action, once):
        typer.echo(json.dumps(result, sort_keys=True))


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
