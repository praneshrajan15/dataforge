"""Operate a customer-owned report folder. No arbitrary remote actions."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click
import httpx
import typer
from pydantic import ValidationError

from dataforge.reports.autonomous import autonomous_app
from dataforge.reports.continuous import Continuous
from dataforge.reports.contract import Contract, Hold, reconcile
from dataforge.reports.contract import discover as candidates
from dataforge.reports.forecast import Forecast, compare
from dataforge.reports.investigate import Endpoint, summarize
from dataforge.reports.investigate import investigate as consult
from dataforge.reports.onboard import History, propose
from dataforge.reports.publication import inspect_history
from dataforge.reports.receiver import ConflictError, parse
from dataforge.reports.runner import Runner, read_inputs, watch_ledger
from dataforge.reports.stage import digest
from dataforge.reports.watch import Watch, decide, preview
from dataforge.reports.worker import Worker


class ReportGroup(typer.core.TyperGroup):
    """Keep sensitive validation inputs, traceback locals and connection strings out of logs."""

    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except (click.exceptions.Exit, click.ClickException, click.Abort):
            raise
        except Exception as exc:
            message = (
                "Operation unresolved. Inspect the local history and verify both destinations."
            )
            if isinstance(exc, Hold):
                message = str(exc)
            elif isinstance(exc, ValidationError):
                message = "Invalid report configuration. Check required fields and value types."
            elif isinstance(exc, FileNotFoundError):
                message = "A required local file is missing."
            elif isinstance(exc, KeyError):
                message = "Check local settings and the report schema."
            elif isinstance(exc, ValueError):
                message = "Invalid input format or value."
            typer.echo(json.dumps({"state": "held", "reason": message}), err=True)
            raise typer.Exit(2) from None


report_app = typer.Typer(
    cls=ReportGroup, help="Inspect and operate versioned report revisions.", no_args_is_help=True
)

report_app.add_typer(autonomous_app, name="autonomous")


def _emit(payload: object) -> None:
    typer.echo(json.dumps(payload, sort_keys=True))


def _runner(folder: Path) -> Runner | Continuous:
    if (folder / "recurring.json").exists() or (folder / ".runner" / "series.json").exists():
        return Continuous(folder)
    return Runner(folder)


@report_app.command()
def issue(folder: Path, outbox: Path | None = None) -> None:
    """Publisher only. Sign an atomic source snapshot for the separate customer runner."""
    from dataforge.reports.issuer import issue_with_file

    _emit(
        {
            "packet": issue_with_file(
                folder, Path(os.environ["DATAFORGE_ISSUER_KEY_FILE"]), outbox=outbox
            )
        }
    )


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
    if (folder / "recurring.json").exists() or (folder / ".runner" / "series.json").exists():
        _emit(Continuous(folder).preview())
        return
    policy, original, source = read_inputs(folder)
    decision = reconcile(policy, original, source)
    facts = parse(source, signed=True)
    interacting = []
    for cell in policy.roster:
        r = cell.rule
        if not r or r.op != "adjust" or cell.key not in decision.edits:
            continue
        parts = [(k, facts[k]) for k in decision.dependencies[cell.key] if facts[k]]
        if len(parts) < 2:
            continue
        # This is a labeled counterfactual using the largest individual input.
        # Exclude fractional partial results and ambiguous ties.
        parts.sort(key=lambda item: abs(item[1]), reverse=True)
        if abs(parts[0][1]) == abs(parts[1][1]):
            continue
        numerator = parts[0][1] * r.numerator
        if numerator % r.denominator:
            continue
        partial = cell.issued + numerator // r.denominator * r.unit
        interacting.append(
            {
                "key": cell.key,
                "inputs": parts,
                "largest_input_only": partial,
                "remaining_difference": decision.values[cell.key] - partial,
            }
        )
    _emit(
        {
            "mode": "shadow",
            "feed": policy.feed,
            "policy": digest(policy.model_dump_json().encode()),
            "issued": digest(original),
            "source": digest(source),
            "interactions": interacting,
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
    if (folder / ".runner" / "series.json").exists():
        _emit(Continuous(folder).inspect())
        return
    policy = Contract.model_validate_json((folder / "contract.json").read_bytes())
    state = folder / ".runner"
    records = inspect_history(state / digest(policy.model_dump_json().encode()))
    try:
        active = (state / "active").exists() and Runner(folder).enabled()
    except (KeyError, OSError, ValueError):
        active = False
    _emit({"feed": policy.feed, "mode": "active" if active else "shadow", "history": records})


@report_app.command()
def connect(folder: Path) -> None:
    """Check the issued blob, local contract and PostgreSQL consumer in shadow mode."""
    _emit(_runner(folder).connect())


@report_app.command()
def activate(folder: Path, confirm: str = typer.Option(...)) -> None:
    """Confirm the enrollment fingerprint on this runner. No publication yet."""
    _runner(folder).activate(confirm)
    _emit({"mode": "active"})


@report_app.command()
def poll(folder: Path) -> None:
    """Claim at most one check or reconciliation via the local service binding."""
    _emit({"state": Worker(_runner(folder)).once()})


@report_app.command()
def run(folder: Path) -> None:
    """Publish or reconcile one locally approved revision."""
    _emit({"state": _runner(folder).run()})


@report_app.command()
def follow(
    folder: Path, interval: int = typer.Option(30, min=10, max=3600), once: bool = False
) -> None:
    """Monitor a standing mandate until disconnected. Use --once with a customer scheduler."""
    from azure.core.exceptions import AzureError
    from psycopg import OperationalError

    runner = Continuous(folder)
    if not runner.connected():
        raise Hold("Connect the standing mandate first")
    worker = Worker(runner) if runner.binding.coordinator else None
    while runner.connected():
        details = {}
        try:
            if worker:
                state = worker.once()
            elif runner.enabled():
                state = runner.run()
            else:
                state = runner.verify()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 409:
                state = "paused_or_lease_changed"
            elif exc.response.status_code in (401, 403):
                raise Hold("Workload access revoked or invalid") from None
            else:
                state = "unavailable"
        except (ValueError, FileNotFoundError, ConflictError) as exc:
            if once:
                raise
            state = "held"
            if isinstance(exc, Hold):
                details["reason"] = str(exc)
        except (AzureError, OperationalError, httpx.HTTPError, TimeoutError):
            # Keep any pending operation intact. Reconcile on the next poll.
            state = "unavailable"
        _emit({"state": state, **details})
        if once:
            if state in ("held", "unresolved", "drift", "paused_or_lease_changed", "unavailable"):
                raise typer.Exit(2)
            return
        time.sleep(interval)
    _emit({"state": "disconnected"})


@report_app.command()
def verify(folder: Path) -> None:
    """Check the live feed and the ordinary subscriber."""
    result = _runner(folder).verify()
    _emit({"state": result})
    if result in ("drift", "unresolved", "held"):
        raise typer.Exit(2)


@report_app.command()
def recover(folder: Path, confirm: str = typer.Option(...)) -> None:
    """Re-publish the original only after an uncontested verified delivery."""
    runner = _runner(folder)
    if isinstance(runner, Continuous):
        check = Worker(runner).authorized if runner.binding.coordinator else None
        _emit({"state": runner.run(recover=True, authorized=check, confirmation=confirm)})
        return
    if confirm != runner.identity:
        raise typer.BadParameter("Confirm the original enrollment identity")
    check = Worker(runner).authorized if runner.binding.coordinator else None
    _emit({"state": runner.run(recover=True, authorized=check)})


@report_app.command()
def reconcile_checkpoint(folder: Path) -> None:
    """Install the local checkpoint already committed at the subscriber, without publishing."""
    Continuous(folder).reconcile_checkpoint()
    _emit({"state": "checkpoint_reconciled"})


@report_app.command()
def allow_reinstatement(folder: Path, confirm: str = typer.Option(...)) -> None:
    """Allow the previewed packet to reintroduce values withdrawn by a previous recovery."""
    Continuous(folder).allow_reinstatement(confirm)
    _emit({"state": "reviewed"})


@report_app.command()
def disconnect(folder: Path) -> None:
    """Revoke future actions without discarding pending evidence."""
    state = folder.resolve(strict=True) / ".runner"
    if state.is_symlink():
        raise typer.BadParameter("Invalid runner directory")
    for flag in ("active", "connected"):
        (state / flag).unlink(missing_ok=True)
    _emit({"mode": "disconnected", "retained": "local journal and recovery material"})
