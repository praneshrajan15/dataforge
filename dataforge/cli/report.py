"""Operate a customer-owned report folder. No arbitrary remote actions."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import typer

from dataforge.reports.contract import discover as candidates
from dataforge.reports.contract import reconcile
from dataforge.reports.forecast import Forecast, compare
from dataforge.reports.investigate import Endpoint, summarize
from dataforge.reports.investigate import investigate as consult
from dataforge.reports.onboard import History, propose
from dataforge.reports.publication import inspect_history
from dataforge.reports.runner import Runner, read_inputs, watch_ledger
from dataforge.reports.stage import digest
from dataforge.reports.watch import Watch, decide, preview
from dataforge.reports.worker import Worker

report_app = typer.Typer(
    help="Inspect and operate versioned report revisions.", no_args_is_help=True
)


def _emit(payload: object) -> None:
    typer.echo(json.dumps(payload, sort_keys=True))


@report_app.command()
def forecast(folder: Path) -> None:
    """Find stable adjustment bounds and compare possible observations without source access."""
    _emit(compare(Forecast.model_validate_json((folder / "forecast.json").read_bytes())))


@report_app.command()
def readiness(folder: Path, confirm: str | None = None) -> None:
    """Preview loss and disclosure. Confirm to use the one approved observation."""
    w = Watch.model_validate_json((folder / "watch.json").read_bytes())
    if confirm is None:
        _emit(preview(w))
        return
    if confirm != w.identity:
        raise typer.BadParameter("Confirm the watch fingerprint")

    def inputs() -> tuple[bytes, bytes]:
        with (
            (folder / "observations.csv").open("rb") as f,
            (folder / "observations.sig").open("rb") as sig,
        ):
            return f.read(8388609), sig.read(65)

    result = decide(
        w,
        watch_ledger(),
        bytes.fromhex(os.environ["DATAFORGE_WATCH_KEY"]),
        now=lambda: datetime.now(UTC),
        fetch=inputs,
    )
    _emit({"result": result, "mode": "shadow"})


@report_app.command()
def discover(folder: Path, history: bool = False) -> None:
    """Find potential key and source relationships in issued.csv and source.csv."""
    issued = (folder / "issued.csv").read_bytes()
    source = (folder / "source.csv").read_bytes()
    if history:
        with (folder / "history.json").open("rb") as f:
            raw = f.read(2_097_153)
        if len(raw) > 2_097_152:
            raise typer.BadParameter("Historical examples exceed 2 MiB")
        _emit(propose(History.model_validate_json(raw), issued, source))
    else:
        _emit(candidates(issued, source))


@report_app.command()
def simulate(folder: Path) -> None:
    """Preview verified changes, local dependencies and protected keys."""
    policy, original, source = read_inputs(folder)
    decision = reconcile(policy, original, source)
    _emit(
        {
            "mode": "shadow",
            "feed": policy.feed,
            "policy": digest(policy.model_dump_json().encode()),
            "issued": digest(original),
            "source": digest(source),
            "protected": [cell.key for cell in policy.roster if not cell.rule],
            "changes": [
                {"key": key, "before": old, "after": new, "depends_on": decision.dependencies[key]}
                for key, (old, new) in decision.edits.items()
            ],
        }
    )


@report_app.command()
def investigate(folder: Path, approved_model: Path | None = None) -> None:
    """Disclose only bounded observations to an explicitly selected local model profile."""
    summary = summarize(*read_inputs(folder))
    endpoint = Endpoint.model_validate_json(approved_model.read_bytes()) if approved_model else None
    _emit(
        {
            "local": summary.model_dump(),
            **consult(summary, endpoint, os.getenv("DATAFORGE_REPORT_MODEL_KEY")),
        }
    )


@report_app.command("inspect")
def inspect_report(folder: Path) -> None:
    """Inspect local grant and journal status without contacting a recipient."""
    policy, _, _ = read_inputs(folder)
    state = folder / ".runner"
    records = inspect_history(state / digest(policy.model_dump_json().encode()))
    active = (state / "active").exists() and Runner(folder).enabled()
    _emit({"feed": policy.feed, "mode": "active" if active else "shadow", "history": records})


@report_app.command()
def connect(folder: Path) -> None:
    """Check the issued blob, local contract and PostgreSQL consumer in shadow mode."""
    _emit(Runner(folder).connect())


@report_app.command()
def activate(folder: Path, confirm: str = typer.Option(...)) -> None:
    """Confirm the enrollment fingerprint on this runner. No publication yet."""
    Runner(folder).activate(confirm)
    _emit({"mode": "active"})


@report_app.command()
def poll(folder: Path) -> None:
    """Claim at most one check or reconciliation via the local service binding."""
    _emit({"state": Worker(Runner(folder)).once()})


@report_app.command()
def run(folder: Path) -> None:
    """Publish or reconcile one locally approved revision."""
    _emit({"state": Runner(folder).run()})


@report_app.command()
def verify(folder: Path) -> None:
    """Check the live feed and the ordinary subscriber."""
    result = Runner(folder).verify()
    _emit({"state": result})
    if result in ("drift", "unresolved"):
        raise typer.Exit(2)


@report_app.command()
def recover(folder: Path, confirm: str = typer.Option(...)) -> None:
    """Re-publish the original only after an uncontested verified delivery."""
    runner = Runner(folder)
    if confirm != runner.identity:
        raise typer.BadParameter("Confirm the original enrollment identity")
    check = Worker(runner).authorized if runner.binding.coordinator else None
    _emit({"state": runner.run(recover=True, authorized=check)})


@report_app.command()
def disconnect(folder: Path) -> None:
    """Revoke future actions without discarding pending evidence."""
    state = folder.resolve(strict=True) / ".runner"
    if state.is_symlink():
        raise typer.BadParameter("Invalid runner directory")
    for flag in ("active", "connected"):
        (state / flag).unlink(missing_ok=True)
    _emit({"mode": "disconnected", "retained": "local journal and recovery material"})
