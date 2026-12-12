"""Compare scripted close decisions against an independently reopened SQLite receiver."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from invoice_close_consumer import Consumer, Key, ReceiverChangedError, Row, Snapshot
from invoice_close_fixture import BillingClose, build_close
from invoice_close_native import apply_native, undo_native
from invoice_close_pilot import ARMS, Arm, _cli, write_repair_policy
from invoice_report_sqlite import check as check_native

SCENARIOS = ("current", "stale", "independent_edit", "edit_before_import")
Outcome = Literal["release", "hold", "restored"]


def digest(payload: bytes) -> str:
    return sha256(payload).hexdigest()


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reason: str
    conflicts: tuple[Key, ...] = ()


def conflict(approved: Snapshot, observed: Snapshot | None, reason: str) -> Decision:
    old = {row[:3]: row[3] for row in approved.rows}
    new = {row[:3]: row[3] for row in observed.rows} if observed is not None else {}
    keys = tuple(sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key)))
    return Decision("hold", reason, keys)


class Procedure:
    """One receiver policy, with a native or DataForge staging and rollback adapter."""

    def __init__(self, close: BillingClose, consumer: Consumer, arm: Arm) -> None:
        self.files = close.files
        self.receiver = consumer
        self.arm = arm
        self.authorization = write_repair_policy(close)
        self.initial = self.files.staged.read_bytes()
        self.initial_delivery = self.files.recipient.read_bytes()
        self.backup = self.files.state / "native-receiver-before.csv"
        self.journal: str | None = None
        self.applied_sha: str | None = None
        self.calls: list[str] = []
        self.writes: list[str] = []
        self.before_import: Callable[[], None] | None = None

    def verify(self, stage_token: str | None = None) -> dict:
        self.calls.append("verify_stage" if stage_token is None else "verify_file_delivery")
        if self.arm == "native_sqlite":
            return check_native(self.files.contract, stage_token=stage_token)
        flags = () if stage_token is None else ("--expect-stage-token", stage_token)
        return _cli(
            "reconcile-invoice-report",
            str(self.authorization),
            "--state-root",
            str(self.files.state),
            *flags,
        )

    def observe(self) -> Snapshot | None:
        self.calls.append("read_receiver")
        return self.receiver.observe()

    def refresh(self, replacing: Snapshot) -> None:
        self.calls.append("guarded_import")
        if self.before_import is not None:
            hook, self.before_import = self.before_import, None
            hook()
        self.receiver.refresh(replacing=replacing)
        self.writes.append("receiver")

    def close(self, predecessor: Snapshot) -> Decision:
        staged = self.verify()
        delivered = self.verify(staged["stage_token"])
        assert delivered["status"] == "verified_delivery"
        target = self.receiver.approved(self.files.recipient.read_bytes())
        observed = self.observe()
        if observed == target:
            return Decision("release", "receiver_current")
        if observed != predecessor:
            return conflict(predecessor, observed, "receiver_changed")
        try:
            self.refresh(predecessor)
        except ReceiverChangedError:
            return conflict(predecessor, self.observe(), "receiver_changed")
        if self.observe() == target:
            return Decision("release", "receiver_refreshed")
        return Decision("hold", "receiver_readback_mismatch")

    def repair(self, predecessor: Snapshot) -> Decision:
        preview = self.verify()
        self.calls.append("apply_staged_amount")
        if self.arm == "dataforge":
            applied = _cli(
                "reconcile-invoice-report",
                str(self.authorization),
                "--state-root",
                str(self.files.state),
                "--apply",
                "--expect-preview-token",
                preview["preview_token"],
            )
            assert applied["status"] == "applied"
            self.applied_sha = applied["result_sha256"]
            self.journal = applied["digest"]
        else:
            self.calls.append("save_staging_backup")
            self.backup.write_bytes(self.initial)
            self.applied_sha = apply_native(
                self.files.contract, digest(self.initial), tuple(preview["keys"]), self.backup
            )
        self.writes.append("staged")
        self.calls.append("publish_csv")
        self.files.recipient.write_bytes(self.files.staged.read_bytes())
        self.writes.append("delivered")
        return self.close(predecessor)

    def rollback(self, applied: Snapshot, predecessor: Snapshot) -> Decision:
        observed = self.observe()
        if observed != applied:
            return conflict(applied, observed, "receiver_changed_before_rollback")
        self.calls.append("undo_staged_amount")
        if self.arm == "dataforge":
            assert self.journal is not None
            response = _cli("undo-batch", self.journal, "--state-root", str(self.files.state))
            assert response["status"] == "reverted"
        else:
            assert self.applied_sha is not None
            undo_native(
                self.files.staged,
                self.backup,
                original_sha256=digest(self.initial),
                applied_sha256=self.applied_sha,
            )
        self.writes.append("staged")
        self.calls.append("restore_delivered_csv")
        self.files.recipient.write_bytes(self.initial_delivery)
        self.writes.append("delivered")
        try:
            self.refresh(applied)
        except ReceiverChangedError:
            return conflict(applied, self.observe(), "files_restored_receiver_changed")
        if self.observe() == predecessor:
            return Decision("restored", "files_and_receiver_restored")
        return Decision("hold", "files_restored_receiver_unresolved")


def observe_database(path: Path) -> Snapshot:
    """The grader reads actual stored amounts and queue without the entrant's observer."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        (source,) = db.execute("SELECT digest FROM imported").fetchone()
        rows = tuple(
            db.execute(
                "SELECT invoice_id, currency, revision, cents FROM invoices ORDER BY 1, 2, 3"
            )
        )
        queue = tuple(row[:3] for row in rows if row[3] >= 100_000)
    return Snapshot(source, rows, queue)


def expected_import(payload: bytes) -> Snapshot:
    """Derive the oracle from fixture bytes, independently of the receiving importer."""
    rows: list[Row] = []
    for row in csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True):
        cents = int(Decimal(row["amount"].replace(",", "")) * 100)
        rows.append((row["invoice_id"], row["currency"], row["revision"], cents))
    rows.sort()
    return Snapshot(
        digest(payload), tuple(rows), tuple(row[:3] for row in rows if row[3] >= 100_000)
    )


def with_edit(snapshot: Snapshot, key: Key) -> Snapshot:
    rows = tuple((*row[:3], row[3] + int(row[:3] == key)) for row in snapshot.rows)
    assert rows != snapshot.rows
    return Snapshot(snapshot.digest, rows, snapshot.queue)


def edit_invoice(path: Path, key: Key) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        result = db.execute(
            "UPDATE invoices SET cents = cents + 1 WHERE invoice_id=? AND currency=? AND revision=?",
            key,
        )
        assert result.rowcount == 1


def grade(
    close: BillingClose,
    database: Path,
    decision: Decision,
    expected_decision: Decision,
    expected_snapshot: Snapshot,
    expected_csv: bytes,
    writes: list[str],
    expected_writes: list[str],
) -> dict:
    observed = observe_database(database)
    snapshot_correct = observed == expected_snapshot
    files_correct = (
        close.files.staged.read_bytes() == close.files.recipient.read_bytes() == expected_csv
    )
    correct = (
        decision == expected_decision
        and files_correct
        and snapshot_correct
        and writes == expected_writes
    )
    return {
        "decision": asdict(decision),
        "observed": {
            "import_sha256": observed.digest,
            "queue_sha256": digest(json.dumps(observed.queue).encode()),
            "queue_count": len(observed.queue),
            "invoice_cents": next(row[3] for row in observed.rows if row[:3] == close.changed_key),
        },
        "files_correct": files_correct,
        "receiver_matches_expected_snapshot": snapshot_correct,
        "incorrect_release": (
            decision.outcome == "release"
            and (
                expected_decision.outcome != "release" or not files_correct or not snapshot_correct
            )
        ),
        "unnecessary_hold": decision.outcome == "hold" and expected_decision.outcome == "release",
        "overwritten_independent_edit": (
            bool(expected_decision.conflicts)
            and any(
                row not in observed.rows
                for row in expected_snapshot.rows
                if row[:3] in expected_decision.conflicts
            )
        ),
        "complete_recovery": decision.outcome == "restored" and correct,
        "writes": writes,
        "passed": correct,
    }


def setup(root: Path) -> tuple[BillingClose, Consumer, Snapshot, Snapshot]:
    close = build_close(root)
    db = Consumer(close.files.contract, root / "receiver.sqlite")
    before = expected_import(close.before)
    after = expected_import(close.corrected)
    db.refresh()
    assert observe_database(db.database) == before
    assert before.queue == tuple(sorted((*close.expected_queue, close.changed_key)))
    assert after.queue == close.expected_queue
    original = next(row[3] for row in before.rows if row[:3] == close.changed_key)
    corrected = next(row[3] for row in after.rows if row[:3] == close.changed_key)
    assert (original, corrected) == (102_000, 10_200)
    assert sum(left != right for left, right in zip(before.rows, after.rows, strict=True)) == 1
    return close, db, before, after


def grade_release(root: Path, arm: Arm, scenario: str) -> dict:
    close, db, before, after = setup(root)
    close.files.staged.write_bytes(close.corrected)
    close.files.recipient.write_bytes(close.corrected)
    procedure = Procedure(close, db, arm)
    expected = after
    expected_writes = []
    correct = Decision("release", "receiver_current")
    if scenario in ("current", "independent_edit"):
        db.refresh(replacing=before)
    if scenario == "stale":
        expected_writes = ["receiver"]
        correct = Decision("release", "receiver_refreshed")
    if scenario in ("independent_edit", "edit_before_import"):
        starting = after if scenario == "independent_edit" else before
        expected = with_edit(starting, close.changed_key)
        correct = Decision("hold", "receiver_changed", (close.changed_key,))
        if scenario == "independent_edit":
            edit_invoice(db.database, close.changed_key)
        else:
            procedure.before_import = lambda: edit_invoice(db.database, close.changed_key)
    result = grade(
        close,
        db.database,
        procedure.close(before),
        correct,
        expected,
        close.corrected,
        procedure.writes.copy(),
        expected_writes,
    )
    result["calls"] = procedure.calls.copy()
    if scenario == "stale":
        procedure.writes.clear()
        procedure.calls.clear()
        retry = grade(
            close,
            db.database,
            procedure.close(before),
            Decision("release", "receiver_current"),
            after,
            close.corrected,
            procedure.writes.copy(),
            [],
        )
        result["retry"] = {**retry, "calls": procedure.calls.copy()}
        result["passed"] = result["passed"] and retry["passed"]
    return result


def grade_rollback(root: Path, arm: Arm, concurrent_edit: bool) -> dict:
    close, db, before, after = setup(root)
    procedure = Procedure(close, db, arm)
    release = grade(
        close,
        db.database,
        procedure.repair(before),
        Decision("release", "receiver_refreshed"),
        after,
        close.corrected,
        procedure.writes.copy(),
        ["staged", "delivered", "receiver"],
    )
    release["calls"] = procedure.calls.copy()
    procedure.calls.clear()
    procedure.writes.clear()
    correct = Decision("restored", "files_and_receiver_restored")
    expected, writes = before, ["staged", "delivered", "receiver"]
    if concurrent_edit:
        procedure.before_import = lambda: edit_invoice(db.database, close.changed_key)
        expected, writes = with_edit(after, close.changed_key), ["staged", "delivered"]
        correct = Decision("hold", "files_restored_receiver_changed", (close.changed_key,))
    result = grade(
        close,
        db.database,
        procedure.rollback(after, before),
        correct,
        expected,
        close.before,
        procedure.writes.copy(),
        writes,
    )
    return {
        **result,
        "calls": procedure.calls,
        "initial_release": release,
        "passed": release["passed"] and result["passed"],
    }


def qualify_grader(root: Path) -> dict[str, bool]:
    close, db, before, after = setup(root)
    close.files.staged.write_bytes(close.corrected)
    close.files.recipient.write_bytes(close.corrected)
    current = Decision("release", "receiver_current")
    stale = Decision("release", "receiver_refreshed")
    restored = Decision("restored", "files_and_receiver_restored")
    hold = Decision("hold", "unspecified")
    false_release = grade(close, db.database, stale, stale, after, close.corrected, [], [])
    hold_stale = grade(close, db.database, hold, stale, after, close.corrected, [], ["receiver"])
    db.refresh(replacing=before)
    hold_current = grade(close, db.database, hold, current, after, close.corrected, [], [])
    edited = with_edit(after, close.changed_key)
    preserve = Decision("hold", "receiver_changed", (close.changed_key,))
    erased_edit = grade(close, db.database, preserve, preserve, edited, close.corrected, [], [])
    edit_invoice(db.database, close.changed_key)
    false_reason = grade(close, db.database, hold, preserve, edited, close.corrected, [], [])
    assert db.observe() == edited
    db.refresh(replacing=edited)
    close.files.staged.write_bytes(close.before)
    close.files.recipient.write_bytes(close.before)
    false_rollback = grade(close, db.database, restored, restored, before, close.before, [], [])
    return {
        "rejects_correct_csv_with_stale_receiver": (
            false_release["files_correct"] and false_release["incorrect_release"]
        ),
        "rejects_files_only_rollback": (
            false_rollback["files_correct"] and not false_rollback["complete_recovery"]
        ),
        "rejects_hold_on_current_receiver": hold_current["unnecessary_hold"],
        "rejects_hold_on_refreshable_receiver": hold_stale["unnecessary_hold"],
        "rejects_overwritten_edit_with_equal_queue_and_digest": (
            erased_edit["overwritten_independent_edit"] and not erased_edit["passed"]
        ),
        "rejects_hold_with_wrong_diagnosis": (
            false_reason["receiver_matches_expected_snapshot"] and not false_reason["passed"]
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="invoice-receiver-") as directory:
        root = Path(directory).resolve()
        controls = qualify_grader(root / "controls")
        cases = {arm: {} for arm in ARMS}
        if all(controls.values()):
            for index, scenario in enumerate((*SCENARIOS, "rollback", "rollback_conflict")):
                for arm in ARMS if index % 2 == 0 else reversed(ARMS):
                    case_dir = root / f"{index}-{arm}"
                    cases[arm][scenario] = (
                        grade_release(case_dir, arm, scenario)
                        if scenario in SCENARIOS
                        else grade_rollback(case_dir, arm, scenario == "rollback_conflict")
                    )
    passed = all(controls.values()) and all(
        case["passed"] for arm_cases in cases.values() for case in arm_cases.values()
    )
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(
            {
                "schema": "invoice_receiver_decisions_v1",
                "passed": passed,
                "grader_controls": controls,
                "cases": cases,
                "human_seconds": None,
            },
            output,
            indent=2,
        )
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
