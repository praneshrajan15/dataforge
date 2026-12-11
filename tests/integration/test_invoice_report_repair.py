"""Exercise the full-report write boundary on disposable, operator-owned fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_invoice_reconciliation import stdio_call
from test_invoice_report import (
    FULL,
    I01,
    I04,
    ReportFiles,
    digest,
    invoice_csv,
    report_files,
    verify_cli,
)
from typer.testing import CliRunner

from dataforge.cli import app

CORRECT = invoice_csv(((I01, "100"), (I04, "102")))


def authorize(files: ReportFiles, *, keys=(I01, I04), allowed=(I04,)) -> Path:
    events = files.state / "events.json"
    events.write_text(
        json.dumps(
            [
                {
                    "key": key,
                    "issuer": "ledger",
                    "action": "issued",
                    "effective_at": "2026-11-29T12:00:00Z",
                }
                for key in keys
            ]
        ),
        encoding="utf-8",
    )
    auth = files.state / "repair.json"
    auth.write_text(
        json.dumps(
            {
                "version": "invoice_report_repair_v1",
                "authorization_id": "close-1",
                "report": str(files.contract),
                "report_sha256": digest(files.contract),
                "events": str(events),
                "events_sha256": digest(events),
                "allowed_keys": [
                    {"invoice_id": a, "currency": b, "revision": c} for a, b, c in allowed
                ],
            }
        ),
        encoding="utf-8",
    )
    return auth


def run(auth: Path, *flags: str) -> dict:
    result = CliRunner().invoke(
        app,
        [
            "reconcile-invoice-report",
            str(auth),
            "--state-root",
            str(auth.parent),
            *flags,
        ],
    )
    assert result.stdout, (result.output, result.exception)
    receipt = json.loads(result.stdout)
    assert result.exit_code == int(receipt["status"] in {"held", "unresolved"})
    return receipt


def test_incomplete_report_blocks_individually_correct_edit(tmp_path: Path) -> None:
    one = invoice_csv(((I01, "1,000"),))
    files = report_files(tmp_path, staged_bytes=one, source_bytes=CORRECT)
    standalone = CliRunner().invoke(
        app,
        [
            "reconcile-csv",
            str(files.reconciliation_policy()),
            "--state-root",
            str(files.state),
        ],
    )
    assert json.loads(standalone.stdout)["status"] == "ready"
    auth = authorize(files, allowed=(I01,))
    for flags in ([], ["--apply", "--expect-preview-token", "0" * 64]):
        receipt = run(auth, *flags)
        assert receipt["status"] == "held"
        assert receipt["code"] == "population_mismatch"
        assert receipt["missing"] == [list(I04)]
        assert files.staged.read_bytes() == files.recipient.read_bytes() == one


def test_independent_events_override_shared_omission(tmp_path: Path) -> None:
    one = invoice_csv(((I01, "1,000"),))
    files = report_files(tmp_path, expected=(I01,), staged_bytes=one, source_bytes=CORRECT)
    assert verify_cli(files)["status"] == "repair_required"
    receipt = run(authorize(files, allowed=(I01,)))
    assert receipt["code"] == "issuance_mismatch"
    assert receipt["missing"] == [list(I04)]
    assert files.staged.read_bytes() == one


def test_report_apply_retry_delivery_and_undo(tmp_path: Path) -> None:
    files = report_files(tmp_path, source_bytes=CORRECT)
    auth = authorize(files)
    preview = run(auth)
    assert preview["status"] == "ready" and preview["keys"] == [list(I04)]
    assert run(auth, "--apply")["status"] == "held"
    flags = ("--apply", "--expect-preview-token", preview["preview_token"])
    applied = run(auth, *flags)
    assert applied["status"] == "applied" and applied["invoice_proof"]["keys"] == [list(I04)]
    assert files.staged.read_bytes() == CORRECT
    assert files.recipient.read_bytes() == FULL
    clean = run(auth)
    assert clean["status"] == "confirmed" and clean["stage_token"]
    assert "invoice_proof" not in clean
    assert run(auth, *flags)["digest"] == applied["digest"]
    assert run(auth, "--apply", "--expect-preview-token", "0" * 64)["status"] == "held"
    stage = verify_cli(files)
    assert verify_cli(files, "delivered", stage["stage_token"])["status"] == "held"
    files.recipient.write_bytes(files.staged.read_bytes())
    assert verify_cli(files, "delivered", stage["stage_token"])["queue"] == []
    undo = CliRunner().invoke(
        app,
        [
            "undo-batch",
            applied["digest"],
            "--state-root",
            str(files.state),
        ],
    )
    assert undo.exit_code == 0, undo.output
    assert files.staged.read_bytes() == FULL
    assert run(auth, *flags)["status"] == "held"
    assert files.recipient.read_bytes() == CORRECT


@pytest.mark.parametrize("role", ["contract", "register", "source", "events", "auth", "staged"])
def test_preview_cannot_outlive_evidence(tmp_path: Path, role: str) -> None:
    files = report_files(tmp_path, source_bytes=CORRECT)
    auth = authorize(files)
    token = run(auth)["preview_token"]
    path = {"events": files.state / "events.json", "auth": auth}.get(role) or getattr(files, role)
    path.write_bytes(path.read_bytes() + b" ")
    before = files.staged.read_bytes()
    assert run(auth, "--apply", "--expect-preview-token", token)["status"] == "held"
    assert files.staged.read_bytes() == before


def test_partial_permission_holds_every_edit(tmp_path: Path) -> None:
    files = report_files(tmp_path, source_bytes=invoice_csv(((I01, "11"), (I04, "12"))))
    assert run(authorize(files))["code"] == "unauthorized_amount"
    assert files.staged.read_bytes() == FULL


def test_check_after_preview_and_inside_write_lock(tmp_path: Path, monkeypatch) -> None:
    from dataforge import invoice_reconciliation as writer

    files = report_files(tmp_path, source_bytes=CORRECT)
    auth = authorize(files)
    token = run(auth)["preview_token"]
    execute = writer._execute_reconciled_csv
    called = []

    def intervene(*args, **kwargs):
        guard = kwargs["check_source"]

        def change_events():
            called.append(True)
            (files.state / "events.json").write_text("[]", encoding="utf-8")
            guard()

        return execute(*args, **{**kwargs, "check_source": change_events})

    monkeypatch.setattr(writer, "_execute_reconciled_csv", intervene)
    assert run(auth, "--apply", "--expect-preview-token", token)["status"] == "held"
    assert called == [True]
    assert files.staged.read_bytes() == FULL


def test_before_cutoff_latest_revision_and_void(tmp_path: Path) -> None:
    files = report_files(tmp_path, source_bytes=CORRECT)
    auth = authorize(files)
    policy = json.loads(auth.read_bytes())
    events = Path(policy["events"])
    history = json.loads(events.read_bytes())
    history.append({**history[0], "key": ["I05", "USD", "R1"]})
    history.extend(
        [
            {**history[2], "action": "voided", "effective_at": "2026-11-30T21:29:59Z"},
            {
                **history[1],
                "action": "revised",
                "key": ["I04", "USD", "R8"],
                "effective_at": "2026-11-30T21:30:00Z",
            },
            {**history[1], "key": ["I04", "USD", "R6"], "effective_at": "2026-11-12T12:00:00Z"},
        ]
    )
    history[1]["action"] = "revised"

    def observe():
        events.write_text(json.dumps(history), encoding="utf-8")
        auth.write_text(json.dumps({**policy, "events_sha256": digest(events)}), encoding="utf-8")
        return run(auth)

    assert observe()["status"] == "ready"
    history[4]["effective_at"] = "2026-11-30T21:29:59Z"
    assert observe()["code"] == "issuance_mismatch"
    history[4]["effective_at"] = history[1]["effective_at"]
    assert observe()["code"] == "ambiguous_order"
    history.pop()
    assert observe()["code"] == "invalid_history"
    assert files.staged.read_bytes() == FULL


def test_report_mcp_is_exclusive(tmp_path: Path) -> None:
    files = report_files(tmp_path, source_bytes=CORRECT)
    auth = authorize(files)
    flags = ["--approval-root", str(files.state), "--invoice-report-repair", str(auth)]

    def call(tool, **args):
        return stdio_call(
            files.staged.parent,
            tool,
            args,
            flags,
            expected_tools={
                "dataforge_reconcile_invoice_report",
                "dataforge_verify_invoice_report",
            },
        )

    repair = "dataforge_reconcile_invoice_report"
    preview = call(repair).structuredContent
    assert preview["status"] == "ready"
    assert call("dataforge_reconcile_csv", mode="apply").isError
    assert call("dataforge_apply_approved_batch", path=str(files.staged), digest="0" * 64).isError
    assert files.staged.read_bytes() == FULL
    result = call(repair, mode="apply", expected_preview_token=preview["preview_token"])
    assert result.structuredContent["status"] == "applied"
    assert files.staged.read_bytes() == CORRECT
    staged = call(repair).structuredContent
    assert staged["stage_token"]
    assert (
        call(
            "dataforge_verify_invoice_report", expected_stage_token=staged["stage_token"]
        ).structuredContent["status"]
        == "held"
    )


def test_read_only_verification_includes_issuance_evidence(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    auth = authorize(files)
    clean = run(auth)
    assert clean["status"] == "confirmed"
    verify = ("--expect-stage-token", clean["stage_token"])
    assert run(auth, *verify)["status"] == "verified_delivery"
    (files.state / "events.json").write_text("[]", encoding="utf-8")
    assert run(auth, *verify)["status"] == "held"
    assert files.staged.read_bytes() == FULL


def test_delivery_token_pins_even_a_valid_replacement_authorization(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    auth = authorize(files)
    old_token = run(auth)["stage_token"]
    auth.write_text(
        json.dumps({**json.loads(auth.read_bytes()), "authorization_id": "close-2"}),
        encoding="utf-8",
    )
    assert run(auth, "--expect-stage-token", old_token)["code"] == "staging_changed"
    new_token = run(auth)["stage_token"]
    assert run(auth, "--expect-stage-token", new_token)["status"] == "verified_delivery"
    assert files.staged.read_bytes() == files.recipient.read_bytes() == FULL


def test_empty_report_is_not_write_authority(tmp_path: Path) -> None:
    files = report_files(tmp_path, expected=(), staged_bytes=invoice_csv(()))
    auth = authorize(files, keys=(), allowed=())
    receipt = run(auth)
    assert receipt["status"] == "confirmed"
    assert run(auth, "--apply", "--expect-preview-token", "0" * 64)["status"] == "held"
