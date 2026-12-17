"""Operator commands for exact batch approval, execution, and undo."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Annotated

import typer

from dataforge.approved_batch import (
    ApprovedBatch,
    BatchOutcomeUnknownError,
    execute_approved_batch,
    inspect_csv_batch,
    record_approval,
)
from dataforge.transactions.files import SourceLockError

StateRoot = Annotated[Path, typer.Option(help="Local, operator-controlled approval directory.")]


def plan_batch(
    source: Path,
    changes: Annotated[Path, typer.Option(help="JSON array of keyed corrections.")],
    out: Annotated[Path, typer.Option(help="New local JSON plan to review and approve.")],
    review_id: Annotated[
        str, typer.Option(help="Fresh review identifier to repeat an undone batch.")
    ] = "",
    keyed_review: Annotated[
        bool, typer.Option(help="Save the business keys so a later reviewer can inspect them.")
    ] = False,
) -> None:
    """Preview exact changes by business key and save an unapproved CSV batch."""
    from dataforge.keyed_batch import KeyedReview, plan_keyed_batch, save_new_plan

    try:
        plan, items = plan_keyed_batch(
            source, changes, review_id=review_id, keyed_review=keyed_review
        )
        save_new_plan(out, plan)
    except (OSError, ValueError, csv.Error) as exc:
        _emit("held", reason=str(exc))
        raise typer.Exit(1) from exc
    for item in items:
        typer.echo(item.model_dump_json(), err=True)
    batch = plan.batch if isinstance(plan, KeyedReview) else plan
    _emit("planned", batch.sha256())


def _emit(status: str, digest: str | None = None, reason: str | None = None) -> None:
    typer.echo(
        json.dumps({"status": status, "digest": digest, "reason": reason}), err=reason is not None
    )


def approve_batch(plan: Path, state_root: StateRoot = Path(".dataforge")) -> None:
    """Review and approve the exact cells in a local JSON plan."""
    from dataforge.keyed_batch import read_keyed_review

    try:
        payload = plan.read_bytes()
        document = json.loads(payload)
        review = None
        if isinstance(document, dict) and document.get("schema_version") == "keyed_review_v1":
            review = read_keyed_review(payload)
            batch = review.verified_batch()
            display = {
                "target": batch.target,
                "source_sha256": batch.source_sha256,
                "review_id": review.review_id,
                "changes": [item.model_dump(mode="json") for item in review.changes],
            }
            typer.echo(json.dumps(display, indent=2), err=True)
        else:
            batch = ApprovedBatch.model_validate_json(payload)
            typer.echo(batch.model_dump_json(indent=2), err=True)
        typer.echo(f"SHA-256 {batch.sha256()}", err=True)
        confirmation = typer.prompt("Type the full reviewed digest to approve", err=True)
        typer.echo(err=True)
        if review is not None and confirmation == batch.sha256():
            review.verified_batch()
        digest = record_approval(batch, confirmation, state_root=state_root)
    except (OSError, ValueError, SourceLockError, csv.Error) as exc:
        _emit("held", reason=str(exc))
        raise typer.Exit(1) from exc
    _emit("approved", digest)


def _execute(digest: str, state_root: Path, *, undo: bool) -> None:
    try:
        status = execute_approved_batch(digest, state_root=state_root, undo=undo)
    except BatchOutcomeUnknownError as exc:
        _emit("unresolved", digest, str(exc))
        raise typer.Exit(1) from exc
    except (OSError, ValueError, SourceLockError, csv.Error) as exc:
        _emit("held", digest, str(exc))
        raise typer.Exit(1) from exc
    _emit(status, digest)


def apply_batch(digest: str, state_root: StateRoot = Path(".dataforge")) -> None:
    """Apply the saved approval without detecting or selecting new edits."""
    _execute(digest, state_root, undo=False)


def undo_batch(digest: str, state_root: StateRoot = Path(".dataforge")) -> None:
    """Undo one committed approval if the affected state still matches."""
    _execute(digest, state_root, undo=True)


def batch_status(digest: str, state_root: StateRoot = Path(".dataforge")) -> None:
    """Compare a saved CSV approval with the observed file after an interruption."""
    try:
        status = inspect_csv_batch(digest, state_root=state_root)
    except (OSError, ValueError, SourceLockError) as exc:
        _emit("held", digest, str(exc))
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(status))
