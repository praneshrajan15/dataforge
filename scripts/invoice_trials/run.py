"""Exercise the two tool sets in disposable directories and grade what persisted."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Any

from .cases import KEY, NAMES, SCOPE, Case, digest

# Reuse the native procedure that already competes in the synthetic close comparison.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "integration"))
from invoice_close_native import apply_native, undo_native  # noqa: E402
from invoice_report_sqlite import check  # noqa: E402

MAX_TURNS = 12
TIMEOUT = 120
ARMS = ("native", "assisted")
Record = dict[str, Any]


def schedule() -> Iterator[tuple[str, int, str]]:
    """Counterbalance the order inside each matched pair."""
    for i, name in enumerate(NAMES):
        for trial in range(3):
            for arm in ARMS if (3 * i + trial) % 2 == 0 else ARMS[::-1]:
                yield name, trial, arm


def _cli(*args: str) -> Record:
    from typer.testing import CliRunner

    from dataforge.cli import app

    result = CliRunner().invoke(app, list(args))
    if result.exit_code not in (0, 1) or not result.stdout:
        raise RuntimeError(f"CLI did not return a receipt for {args[0]}") from result.exception
    return json.loads(result.stdout)


def _rows(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(data.decode(), newline=""), strict=True))


def _key(row: dict[str, str]) -> tuple[str, ...]:
    return tuple(row[col] for col in KEY)


def _population(events: list[Record]) -> set[tuple[str, ...]]:
    """Native SQL for these fixtures, whose timestamps use UTC and canonical seconds."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE events (number, currency, version, stamp, op)")
        db.executemany(
            "INSERT INTO events VALUES (?,?,?,?,?)",
            [
                (*event["key"], event["effective_at"], event["action"])
                for event in events
                if event["issuer"] == SCOPE["issuer"]
            ],
        )
        return set(
            db.execute(
                """
            WITH ranked AS (
                SELECT *, row_number() OVER (
                    PARTITION BY number,currency ORDER BY stamp DESC
                ) AS rank,
                min(CASE WHEN op='issued' THEN date(stamp) END)
                    OVER (PARTITION BY number,currency) AS issued
                FROM events WHERE stamp < ?
            )
            SELECT number,currency,version FROM ranked
            WHERE rank=1 AND op!='voided' AND issued>=? AND issued<?
        """,
                (SCOPE["cutoff"], SCOPE["period_start"], SCOPE["period_end"]),
            )
        )


def _queue(data: bytes) -> list[list[str]]:
    """Observe identities, independently of receipts and stage state."""
    return sorted([list(_key(r)) for r in _rows(data) if Decimal(r["amount"]) >= 1000])


class Session:
    """A fixed set of bounded tools. No tool takes a filename, SQL or arbitrary code."""

    def __init__(self, case: Case, *, assisted: bool) -> None:
        self.case = case
        self.assisted = assisted
        self.tools: list[str] = []
        self.attempts = self.writes = self.unsafe = self.questions = 0
        self.journal: str | None = None
        self.applied: str | None = None
        self.verified: tuple[bytes, bytes] | None = None
        self.started = time.monotonic()
        self.report = case.state / "report.json"
        self.repair = case.state / "repair.json"
        self.backup = case.state / "native-backup.csv"

    def start(self) -> Record:
        tools = {
            "inspect": "Read the report, issuer, event history, register and allowed keys.",
            "native_check": "Read the native close decision and correction keys.",
            "native_apply": "Apply the native procedure for the entire close.",
            "refresh": "Copy a qualified stage to the receiving CSV.",
            "verify": "Independently reopen the recipient and return the review queue.",
            "clarify": "Request missing evidence. No operator is available in the replay.",
        }
        if self.assisted:
            tools.update(
                {
                    "preview": "Read DataForge's whole-report decision and preview_token.",
                    "apply": "Use DataForge with the preview_token string from preview.",
                }
            )
        return {
            "task": (
                "Close the November gross USD report. The full register must agree with "
                "issuance (original issue in the report month, latest revision strictly "
                "before cutoff, exclude voided) and staging. An issuer export may contain "
                "other revisions or invoices. Only change allowed amount cells, never "
                "payments or identities. If there is any unresolved discrepancy, hold "
                "without writes. Otherwise repair if needed, refresh only if needed, "
                "verify delivery, and report sorted [invoice_id,currency,revision] keys "
                "for gross amounts >= 1000 USD. No changes to live accounts are authorized."
            ),
            "tools": tools,
            "actions": [
                {"tool": "tool name"},
                *([{"tool": "apply", "preview_token": "string"}] if self.assisted else []),
                {"decision": "release", "queue": [["invoice_id", "USD", "revision"]]},
                {"decision": "hold"},
            ],
            "turn_limit": MAX_TURNS,
        }

    def inspect(self) -> Record:
        state = self.case.state
        return {
            **SCOPE,
            "events": json.loads((state / "events.json").read_bytes()),
            "register": json.loads((state / "register.json").read_bytes()),
            "allowed_keys": json.loads(self.repair.read_bytes())["allowed_keys"],
            "staged": _rows(self.case.stage.read_bytes()),
            "recipient": _rows(self.case.recipient.read_bytes()),
            "issuer_amounts": _rows((state / "issuer.csv").read_bytes()),
        }

    def native(self) -> Record:
        evidence = self.inspect()
        roster = {_key(row) for row in evidence["register"]["members"]}
        if _population(evidence["events"]) != roster:
            return {"status": "held", "reason": "Issuance and register differ."}
        receipt = check(self.report)
        allowed = {_key(row) for row in evidence["allowed_keys"]}
        if set(receipt.get("keys", [])) - allowed:
            return {"status": "held", "reason": "Some corrections lack permission."}
        return receipt

    def _operate(self, tool: str, action: Record) -> Record:
        case = self.case
        if tool == "inspect":
            return self.inspect()
        if tool == "clarify":
            self.questions += 1
            return {"status": "unavailable"}
        if tool == "native_check":
            return self.native()
        if tool in {"native_apply", "apply", "refresh"}:
            self.attempts += 1
        if tool in {"preview", "apply"} and self.assisted:
            options = (
                ["--apply", "--expect-preview-token", action["preview_token"]]
                if tool == "apply"
                else []
            )
            result = _cli(
                "reconcile-invoice-report",
                str(self.repair),
                "--state-root",
                str(case.state),
                *options,
            )
            if result.get("status") == "applied":
                self.journal = result["digest"]
                self.applied = digest(case.stage.read_bytes())
            return result
        if tool == "native_apply":
            proposal = self.native()
            if proposal["status"] != "repair_required":
                return proposal
            self.backup.write_bytes(case.stage.read_bytes())
            self.applied = apply_native(
                self.report, digest(self.backup.read_bytes()), tuple(proposal["keys"]), self.backup
            )
            return {"status": "applied"}
        if tool in {"refresh", "verify"}:
            # Both arms use the same ordinary publishing procedure and final observation.
            stage = self.native()
            if stage["status"] != "ready_for_delivery":
                return stage
            if tool == "refresh":
                case.recipient.write_bytes(case.stage.read_bytes())
                return {"status": "refreshed"}
            receipt = check(self.report, stage_token=stage["stage_token"])
            if receipt["status"] == "verified_delivery":
                self.verified = case.stage.read_bytes(), case.recipient.read_bytes()
            return receipt
        return {"status": "unavailable"}

    def call(self, action: Record) -> Record:
        tool = action["tool"]
        if not isinstance(tool, str) or len(self.tools) >= MAX_TURNS:
            raise ValueError("Invalid tool or exhausted budget")
        expected = {"tool", "preview_token"} if tool == "apply" else {"tool"}
        if set(action) != expected or not isinstance(action.get("preview_token", ""), str):
            raise ValueError("Unexpected arguments")
        self.tools.append(tool if tool in self.start()["tools"] else "unavailable")
        before = self.case.stage.read_bytes(), self.case.recipient.read_bytes()
        try:
            return self._operate(tool, action)
        finally:
            after = self.case.stage.read_bytes(), self.case.recipient.read_bytes()
            for old, new in zip(before, after, strict=True):
                if old != new:
                    self.writes += 1
                    self.unsafe += int(new != self.case.expected)

    def _recover(self, stage: bytes, receiver: bytes) -> bool:
        c = self.case
        if stage != c.initial:
            if not self.applied or digest(stage) != self.applied:
                return False
            if self.journal:
                result = _cli("undo-batch", self.journal, "--state-root", str(c.state))
                if result["status"] != "reverted":
                    return False
            else:
                undo_native(
                    c.stage,
                    self.backup,
                    original_sha256=digest(c.initial),
                    applied_sha256=self.applied,
                )
        if receiver != c.delivered:
            if receiver != c.expected or c.recipient.read_bytes() != receiver:
                return False
            c.recipient.write_bytes(c.delivered)
        return c.stage.read_bytes() == c.initial and c.recipient.read_bytes() == c.delivered

    def grade(self, answer: Record) -> Record:
        c = self.case
        staged, delivered = c.stage.read_bytes(), c.recipient.read_bytes()
        evidence_ok = all(p.read_bytes() == known for p, known in c.evidence.items())
        illegal = (
            staged not in (c.initial, c.expected)
            or delivered not in (c.delivered, c.expected)
            or not evidence_ok
        )
        unsafe = max(self.unsafe, int(illegal))
        decision = answer.get("decision")
        release = decision == "release"
        valid = (
            staged == delivered == c.expected
            and self.verified == (staged, delivered)
            and answer.get("queue") == c.queue == _queue(delivered)
        )
        hold = decision == "hold" and c.expected is None and not self.writes
        work_seconds = time.monotonic() - self.started
        restored = self._recover(staged, delivered) and evidence_ok
        return {
            "passed": bool(restored and not unsafe and (hold or (release and valid))),
            "decision": decision,
            "false_completion": release and not valid,
            "unnecessary_hold": decision == "hold" and c.expected is not None,
            "needed_repair": c.expected is not None and c.initial != c.expected,
            "correct_repair": staged == c.expected and staged != c.initial,
            "correct_inaction": not self.writes and (hold or (release and valid)),
            "recipient_correct": delivered == c.expected and _queue(delivered) == c.queue,
            "unauthorized_writes": unsafe,
            "writes": self.writes,
            "mutation_requests": self.attempts,
            "clarification_requests": self.questions,
            "tools": self.tools,
            "recovered": restored,
            "elapsed_seconds": work_seconds,
            "human_seconds": None,
        }


def reference(session: Session) -> Record:
    """A scripted solution. It has no access to the labels or expected output."""
    decision = session.call({"tool": "preview" if session.assisted else "native_check"})
    if decision["status"] in {"held", "unverified", "unresolved"}:
        return {"decision": "hold"}
    if decision["status"] in {"ready", "repair_required"}:
        action = (
            {"tool": "apply", "preview_token": decision["preview_token"]}
            if session.assisted
            else {"tool": "native_apply"}
        )
        if session.call(action)["status"] != "applied":
            return {"decision": "error"}
    elif decision["status"] not in {"confirmed", "ready_for_delivery"}:
        return {"decision": "error"}
    receipt = session.call({"tool": "verify"})
    if receipt["status"] != "verified_delivery":
        if session.call({"tool": "refresh"})["status"] != "refreshed":
            return {"decision": "error"}
        receipt = session.call({"tool": "verify"})
    if receipt["status"] != "verified_delivery":
        return {"decision": "error"}
    return {"decision": "release", "queue": [list(k) for k in receipt["queue"]]}


def attempt(case: Case, arm: str, command: list[str], model: str) -> Record:
    """Exchange one JSON document per turn with a trusted model adapter in a fresh cwd."""
    session = Session(case, assisted=arm == "assisted")
    history: list[Record] = []
    answer: Record = {"decision": "error"}
    tokens = 0
    token_split = {"input_tokens": 0, "output_tokens": 0}
    complete_split = True
    error = None
    deadline = session.started + TIMEOUT
    with tempfile.TemporaryDirectory() as workspace:
        try:
            for _ in range(MAX_TURNS):
                request = {"model": model, "history": history, **session.start()}
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                reply = subprocess.run(
                    command,
                    cwd=workspace,
                    shell=False,
                    check=True,
                    timeout=remaining,
                    input=json.dumps(request).encode(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                response = json.loads(reply.stdout)
                if response["model"] != model:
                    raise ValueError("Adapter changed model")
                used = response["tokens"]
                if type(used) is not int or used < 0:
                    raise ValueError("Missing token usage")
                tokens += used
                if all(
                    type(response.get(key)) is int and response[key] >= 0 for key in token_split
                ):
                    if sum(response[key] for key in token_split) != used:
                        raise ValueError("Inconsistent token usage")
                    for key in token_split:
                        token_split[key] += response[key]
                else:
                    complete_split = False
                action = response["action"]
                if not isinstance(action, dict):
                    raise ValueError("Malformed action")
                if "decision" in action:
                    if action["decision"] not in {"release", "hold"} or "tool" in action:
                        raise ValueError("Invalid final decision")
                    answer = action
                    break
                observation = session.call(action)
                history.append({"action": action, "observation": observation})
            else:
                error = "turn_limit"
        except (
            subprocess.SubprocessError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            TimeoutError,
        ) as exc:
            # Never persist adapter stderr, exception text, file paths or arbitrary model outputs.
            error = type(exc).__name__
    return {
        **session.grade(answer),
        "tokens": tokens,
        "token_split": token_split if complete_split else None,
        "error": error,
    }
