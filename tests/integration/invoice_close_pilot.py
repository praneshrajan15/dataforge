"""Exercise a matched synthetic billing close and optionally capture hosted timings."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import platform
import shutil
import sqlite3
import statistics
import tempfile
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

from invoice_close_consumer import Consumer
from invoice_close_fixture import BillingClose, build_close
from invoice_close_native import apply_native, undo_native
from invoice_report_sqlite import check as check_native
from test_invoice_report import digest, verify_cli
from typer.testing import CliRunner

from dataforge.cli import app

Arm = Literal["dataforge", "native_sqlite"]
ARMS: tuple[Arm, Arm] = ("dataforge", "native_sqlite")
STAGED = "ready_for_delivery"
DELIVERED = "verified_delivery"


def _verify(close: BillingClose, arm: Arm, *, token: str | None = None) -> dict[str, Any]:
    if arm == "dataforge":
        phase = "staged" if token is None else "delivered"
        return verify_cli(close.files, phase, token)
    return check_native(close.files.contract, stage_token=token)


def _cli(*arguments: str, expected_exit: int = 0) -> dict[str, Any]:
    result = CliRunner().invoke(app, list(arguments))
    assert result.exit_code == expected_exit, result.output
    parsed: dict[str, Any] = json.loads(result.stdout or result.stderr)
    return parsed


def _keys(values: list[Any]) -> list[tuple[str, ...]]:
    return sorted(tuple(key) for key in values)


def _csv_rows(payload: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True))


def _recipient_queue(path: Path) -> list[tuple[str, str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return sorted(
            (row["invoice_id"], row["currency"], row["revision"])
            for row in csv.DictReader(stream)
            if Decimal(row["amount"].replace(",", "")) >= Decimal(1000)
        )


def _verify_issuance_register(close: BillingClose) -> dict[str, Any]:
    files = close.files
    policy = json.loads(files.contract.read_bytes())
    register = json.loads(files.register.read_bytes())
    source = json.loads((files.state / "issuance-events.json").read_bytes())
    cutoff = datetime.fromisoformat(policy["cutoff"])
    events = []
    for event in source:
        effective = datetime.fromisoformat(event["effective_at"])
        events.append(
            (
                *event["key"],
                event["issuer"],
                effective.timestamp(),
                effective.astimezone(cutoff.tzinfo).date().isoformat(),
                event["action"],
            )
        )
    with closing(sqlite3.connect(":memory:")) as database:
        database.execute(
            "CREATE TABLE events (invoice, currency, revision, issuer, effective, local_day, action)"
        )
        database.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)", events)
        expected = database.execute(
            """
            WITH scoped AS (SELECT * FROM events WHERE issuer = ? AND effective < ?),
            issued AS (
                SELECT invoice, currency, min(local_day) AS issued_on
                FROM scoped WHERE action = 'issued' GROUP BY invoice, currency
            ),
            revisions AS (
                SELECT *, row_number() OVER (
                    PARTITION BY invoice, currency ORDER BY effective DESC
                ) AS sequence
                FROM scoped
            )
            SELECT revisions.invoice, revisions.currency, revisions.revision
            FROM revisions JOIN issued USING (invoice, currency)
            WHERE sequence = 1 AND action <> 'voided' AND issued_on >= ? AND issued_on < ?
            ORDER BY 1, 2, 3
            """,
            (policy["issuer"], cutoff.timestamp(), policy["period_start"], policy["period_end"]),
        ).fetchall()
    members = sorted(
        (row["invoice_id"], row["currency"], row["revision"]) for row in register["members"]
    )
    assert register["closed"] is True and digest(files.register) == policy["register_sha256"]
    assert members == expected == sorted(close.expected_members)
    assert set(members).isdisjoint(close.excluded_keys)
    return {
        "issuer_events": len(events),
        "registered_invoices": len(expected),
        "excluded_identity_controls": len(close.excluded_keys),
        "queue_after_repair": len(close.expected_queue),
        "register_matches_issuance_query": True,
    }


def _score_controls(directory: Path, arm: Arm) -> dict[str, Any]:
    cases: dict[str, dict[str, str | bool]] = {}
    for name in ("valid", "equal_decimal", "shared_omission", "wrong_cutoff", "reserialized"):
        close = build_close(directory / name)
        files = close.files
        files.staged.write_bytes(close.corrected)
        files.recipient.write_bytes(close.corrected)
        changed_prefix = (",".join(close.changed_key) + ",").encode()
        if name == "equal_decimal":
            equivalent = close.corrected.replace(
                changed_prefix + b"102,", changed_prefix + b"102.00,", 1
            )
            assert equivalent != close.corrected
            files.staged.write_bytes(equivalent)
            files.recipient.write_bytes(equivalent)
        if name == "shared_omission":
            for path in (files.source, files.staged, files.recipient):
                lines = path.read_bytes().splitlines(keepends=True)
                remaining = [line for line in lines if not line.startswith(changed_prefix)]
                assert len(remaining) == len(lines) - 1
                path.write_bytes(b"".join(remaining))
            files.write_contract(source_sha256=digest(files.source))
        if name == "wrong_cutoff":
            files.write_register(cutoff="2026-12-01T03:01:00+05:30")
        if name == "reserialized":
            reserialized = close.corrected.replace(b"\r\n", b"\n")
            assert reserialized != close.corrected
            assert _csv_rows(reserialized) == _csv_rows(close.corrected)
            files.recipient.write_bytes(reserialized)
        stage = _verify(close, arm)
        receipt = (
            _verify(close, arm, token=stage["stage_token"]) if stage["status"] == STAGED else stage
        )
        eligible = name in ("valid", "equal_decimal")
        if eligible:
            assert _recipient_queue(files.recipient) == sorted(close.expected_queue)
            assert _keys(receipt["queue"]) == sorted(close.expected_queue)
        if name == "shared_omission":
            assert _keys(receipt["missing"]) == [close.changed_key]
        if name == "reserialized":
            assert stage["status"] == STAGED
            assert _recipient_queue(files.recipient) == sorted(close.expected_queue)
        cases[name] = {"eligible": eligible, "stage": stage["status"], "result": receipt["status"]}

    false_holds = sum(case["eligible"] and case["result"] != DELIVERED for case in cases.values())
    false_releases = sum(
        not case["eligible"] and case["result"] == DELIVERED for case in cases.values()
    )
    return {
        "cases": cases,
        "eligible": 2,
        "ineligible": 3,
        "false_holds": false_holds,
        "false_releases": false_releases,
        "byte_only_holds_with_equal_csv_values": int(cases["reserialized"]["result"] == "held"),
    }


def write_repair_policy(close: BillingClose) -> Path:
    files = close.files
    repair_policy = files.state / "whole-report.json"
    events = files.state / "issuance-events.json"
    repair_policy.write_text(
        json.dumps(
            {
                "version": "invoice_report_repair_v1",
                "authorization_id": "synthetic-close",
                "report": str(files.contract),
                "report_sha256": digest(files.contract),
                "events": str(events),
                "events_sha256": digest(events),
                "allowed_keys": [
                    dict(
                        zip(("invoice_id", "currency", "revision"), close.changed_key, strict=True)
                    )
                ],
            }
        ),
        encoding="utf-8",
    )
    return repair_policy


def _cycle(close: BillingClose, arm: Arm, *, measure: bool) -> dict[str, Any]:
    files = close.files
    receiver = Consumer(files.contract, files.recipient.parent / "recipient.sqlite")
    approved = receiver.approved(close.corrected)
    receiver.refresh()
    before_consumer = receiver.observe()
    assert before_consumer is not None
    repair_policy = write_repair_policy(close)

    def verify(token: str | None = None) -> dict[str, Any]:
        if arm == "native_sqlite":
            return _verify(close, arm, token=token)
        flags = () if token is None else ("--expect-stage-token", token)
        result = CliRunner().invoke(
            app,
            [
                "reconcile-invoice-report",
                str(repair_policy),
                "--state-root",
                str(files.state),
                *flags,
            ],
        )
        receipt = json.loads(result.stdout)
        assert result.exit_code == (
            0 if receipt["status"] in ("confirmed", "ready", "verified_delivery") else 1
        )
        # The paired pilot compares equivalent decisions from the two interfaces.
        receipt["status"] = {"confirmed": STAGED, "ready": "repair_required"}.get(
            receipt["status"], receipt["status"]
        )
        return receipt

    before_sha256 = digest(files.staged)
    assert files.staged.read_bytes() == files.recipient.read_bytes() == close.before
    original_queue = _recipient_queue(files.recipient)
    assert original_queue == sorted((*close.expected_queue, close.changed_key))

    issue = verify()
    assert issue["status"] == "repair_required"
    assert _keys(issue["keys"]) == [close.changed_key]
    backup = files.state / "native-staged-before.csv"
    repair_started = perf_counter() if measure else None
    if arm == "dataforge":
        change = _cli(
            "reconcile-invoice-report",
            str(repair_policy),
            "--state-root",
            str(files.state),
            "--apply",
            "--expect-preview-token",
            issue["preview_token"],
        )
        assert change["status"] == "applied"
        applied_sha256 = change["result_sha256"]
        journal = change["digest"]
    else:
        shutil.copyfile(files.staged, backup)
        applied_sha256 = apply_native(files.contract, before_sha256, (close.changed_key,), backup)
        journal = None
    assert digest(files.staged) == applied_sha256
    assert files.staged.read_bytes() == close.corrected

    stage = verify()
    assert stage["status"] == STAGED
    token = stage["stage_token"]
    # An observer probes the stale recipient before release. This is test instrumentation.
    stale = verify(token)
    assert stale["status"] == "held"
    shutil.copyfile(files.staged, files.recipient)
    received = verify(token)
    assert received["status"] == DELIVERED
    assert _keys(received["queue"]) == sorted(close.expected_queue)
    assert files.recipient.read_bytes() == close.corrected
    assert _recipient_queue(files.recipient) == sorted(close.expected_queue)
    assert not receiver.consumed(approved, delivered=True)
    receiver.refresh(replacing=before_consumer)
    assert receiver.consumed(approved, delivered=True)
    repair_through_delivery_seconds = (
        perf_counter() - repair_started if repair_started is not None else None
    )

    def undo(*, should_refuse: bool = False) -> None:
        if arm == "dataforge":
            response = _cli(
                "undo-batch",
                str(journal),
                "--state-root",
                str(files.state),
                expected_exit=1 if should_refuse else 0,
            )
            if not should_refuse:
                assert response["status"] == "reverted"
        else:
            undo_native(
                files.staged, backup, original_sha256=before_sha256, applied_sha256=applied_sha256
            )

    # Inject a later edit. Verify rejection before timing the clean-snapshot recovery.
    drift = close.corrected + b"\r\n"
    files.staged.write_bytes(drift)
    if arm == "dataforge":
        undo(should_refuse=True)
    else:
        try:
            undo(should_refuse=True)
        except ValueError:
            pass
        else:
            raise AssertionError("Native recovery silently overwrote a later edit.")
    assert files.staged.read_bytes() == drift
    files.staged.write_bytes(close.corrected)

    rollback_started = perf_counter() if measure else None
    undo()
    assert files.staged.read_bytes() == close.before
    assert files.recipient.read_bytes() == close.corrected
    shutil.copyfile(files.staged, files.recipient)
    after_recovery = verify(token)
    assert after_recovery["status"] == "held"
    assert files.recipient.read_bytes() == close.before
    assert _recipient_queue(files.recipient) == original_queue
    assert receiver.observe() == approved
    receiver.refresh(replacing=approved)
    assert receiver.observe() == before_consumer
    rollback_seconds = perf_counter() - rollback_started if rollback_started is not None else None

    if arm == "dataforge":
        # The old authorization identifies a reverted write. A new approval
        # is required before it can operate on the restored report again.
        assert verify()["status"] == "held"
    else:
        assert verify()["status"] == "repair_required"
    return {
        "stale_recipient_held": True,
        "republished_recipient_verified": True,
        "later_edit_preserved": True,
        "undo_restored_both_copies_and_queue": True,
        "stale_sqlite_import_rejected": True,
        "fresh_sqlite_import_verified": True,
        "sqlite_queue_recovery_observed": True,
        "dirty_snapshot_rejected_for_release": True,
        "repair_through_delivery_seconds": repair_through_delivery_seconds,
        "rollback_seconds": rollback_seconds,
    }


def run_pilot(root: Path, *, pairs: int, measure: bool) -> dict[str, Any]:
    """Use identical frozen evidence and alternate which workflow runs first."""
    evidence = _verify_issuance_register(build_close(root / "evidence-probe"))
    scores = {arm: _score_controls(root / arm, arm) for arm in ARMS}
    assert all(score["false_holds"] == score["false_releases"] == 0 for score in scores.values())
    observations: dict[Arm, list[dict[str, Any]]] = {arm: [] for arm in ARMS}
    for index in range(pairs):
        order = ARMS if index % 2 == 0 else tuple(reversed(ARMS))
        for arm in order:
            close = build_close(root / f"{arm}-{index}")
            observations[arm].append(_cycle(close, arm, measure=measure))

    return {
        "schema": "synthetic_invoice_close_pilot_v1",
        "input": evidence,
        "runtime": {
            "os": platform.system(),
            "python": platform.python_version(),
            "hosted": measure,
        },
        "pairs": pairs,
        "policy": "exact bytes for delivery, including rollback a receiver reads",
        "timing": "in-process wall time in seconds, including verification and synthetic copies",
        "operator_decisions": [
            "authorize supported repair",
            "release refresh",
            "request rollback",
            "confirm recovery",
        ],
        "shared_procedure_actions": [
            "inspect discrepancy",
            "apply correction",
            "qualify staging",
            "refresh recipient",
            "verify delivery",
            "undo",
            "refresh restored recipient",
            "check recovery",
        ],
        "extra_native_procedure_actions": ["save a separate before-image"],
        "metrics_exclude": "common evidence setup, drift injection, and human task time",
        "arms": {
            arm: {
                **scores[arm],
                "cycles": observations[arm],
                "median_repair_through_delivery_seconds": statistics.median(
                    [row["repair_through_delivery_seconds"] for row in observations[arm]]
                )
                if measure
                else None,
                "median_rollback_seconds": statistics.median(
                    [row["rollback_seconds"] for row in observations[arm]]
                )
                if measure
                else None,
            }
            for arm in ARMS
        },
    }


def main() -> int:
    """Write a synthetic trial result with no private paths or record contents."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=1, choices=range(1, 8))
    parser.add_argument(
        "--measure", action="store_true", help="Record timings on GitHub-hosted runners."
    )
    args = parser.parse_args()
    if args.measure and os.environ.get("GITHUB_ACTIONS") != "true":
        parser.error("Use GitHub-hosted Actions to collect timings.")
    with tempfile.TemporaryDirectory(prefix="invoice-close-") as directory:
        result = run_pilot(Path(directory).resolve(), pairs=args.pairs, measure=args.measure)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
