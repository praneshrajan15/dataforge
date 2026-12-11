"""Test what the authorized invoice report actually delivers."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest
from test_invoice_reconciliation import stdio_call
from typer.testing import CliRunner

from dataforge.cli import app

I01 = ("I01", "USD", "R7")
I04 = ("I04", "USD", "R7")
I99 = ("I99", "USD", "R7")
ISSUER = "ledger"
EDITION = "E2"
BASIS = "gross_total_usd_major"


def invoice_csv(
    records: tuple[tuple[tuple[str, str, str], str], ...],
    *,
    issuer: str = ISSUER,
    edition: str = EDITION,
    basis: str = BASIS,
) -> bytes:
    """Create a disposable CSV without depending on the report reader."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        ["invoice_id", "currency", "revision", "amount", "issuer", "edition", "amount_basis"]
    )
    for key, amount in records:
        writer.writerow([*key, amount, issuer, edition, basis])
    return buffer.getvalue().encode("utf-8")


FULL = invoice_csv(((I01, "100"), (I04, "1,020")))
SUBSET = invoice_csv(((I01, "100"),))
SWAP = invoice_csv(((I01, "100"), (I99, "1,020")))


@dataclass(frozen=True)
class ReportFiles:
    """Keep operator evidence and the two report paths distinct in every test."""

    staged: Path
    recipient: Path
    source: Path
    register: Path
    contract: Path
    state: Path

    def write_contract(self, **changes: object) -> None:
        """Simulate a newly authorized contract using the named changes."""
        policy = json.loads(self.contract.read_bytes())
        policy.update(changes)
        self.contract.write_text(json.dumps(policy), encoding="utf-8")

    def write_register(self, *, pin: bool = True, **changes: object) -> None:
        """Change the producer evidence and optionally issue its new digest."""
        register = json.loads(self.register.read_bytes())
        register.update(changes)
        self.register.write_text(json.dumps(register), encoding="utf-8")
        if pin:
            self.write_contract(register_sha256=digest(self.register))

    def reconciliation_policy(self) -> Path:
        """Authorize only the existing gross-amount repair for the staged file."""
        path = self.state / "repair.json"
        path.write_text(
            json.dumps(
                {
                    "version": "invoice_csv_reconciliation_v1",
                    "authorization_id": "source-backed-amount-only",
                    "target": str(self.staged),
                    "source": str(self.source),
                    "source_sha256": digest(self.source),
                    "issuer": ISSUER,
                    "edition": EDITION,
                }
            ),
            encoding="utf-8",
        )
        return path


def digest(path: Path) -> str:
    """Calculate the digest used by the operator contract."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report_files(
    tmp_path: Path,
    *,
    expected: tuple[tuple[str, str, str], ...] = (I01, I04),
    staged_bytes: bytes = FULL,
    source_bytes: bytes = FULL,
    scope: str = "full_period",
) -> ReportFiles:
    """Freeze report intent independently of the staged and source rows."""
    data = tmp_path.resolve() / "data"
    data.mkdir()
    state = tmp_path.resolve() / "operator"
    state.mkdir(mode=0o700)
    files = ReportFiles(
        data / "stage.csv",
        data / "received.csv",
        state / "issuer.csv",
        state / "register.json",
        state / "contract.json",
        state,
    )
    files.staged.write_bytes(staged_bytes)
    files.recipient.write_bytes(staged_bytes)
    files.source.write_bytes(source_bytes)
    report_scope = {
        "report_id": "month-end",
        "scope": scope,
        "issuer": ISSUER,
        "edition": EDITION,
        "period_start": "2026-11-01",
        "period_end": "2026-12-01",
        "cutoff": "2026-12-01T03:00:00+05:30",
    }
    files.register.write_text(
        json.dumps(
            {
                **report_scope,
                "closed": True,
                "producer": "independent-issuance-register",
                "members": [
                    {"invoice_id": number, "currency": currency, "revision": revision}
                    for number, currency, revision in expected
                ],
            }
        ),
        encoding="utf-8",
    )
    files.contract.write_text(
        json.dumps(
            {
                **report_scope,
                "version": "invoice_csv_report_v1",
                "amount_basis": BASIS,
                "staged": str(files.staged),
                "recipient": str(files.recipient),
                "source": str(files.source),
                "source_sha256": digest(files.source),
                "register": str(files.register),
                "register_sha256": digest(files.register),
            }
        ),
        encoding="utf-8",
    )
    return files


def verify_cli(files: ReportFiles, phase: str = "staged", token: str | None = None) -> dict:
    """Check the real CLI and its automation-visible exit status."""
    args = [
        "verify-invoice-report",
        str(files.contract),
        "--state-root",
        str(files.state),
        "--phase",
        phase,
    ]
    if token is not None:
        args += ["--expect-stage-token", token]
    result = CliRunner().invoke(app, args)
    assert result.stdout, result.output
    receipt = json.loads(result.stdout)
    assert result.exit_code == (
        0 if receipt["status"] in {"ready_for_delivery", "verified_delivery"} else 1
    )
    return receipt


@pytest.mark.parametrize(
    ("snapshot", "unexpected"),
    [(SUBSET, []), (SWAP, [list(I99)])],
    ids=["shared-omission", "equal-total-substitution"],
)
def test_matching_files_cannot_override_registered_full_population(
    tmp_path: Path, snapshot: bytes, unexpected: list[list[str]]
) -> None:
    files = report_files(tmp_path, staged_bytes=snapshot, source_bytes=snapshot)
    receipt = verify_cli(files)
    assert receipt["status"] == "held"
    assert receipt["missing"] == [list(I04)]
    assert receipt["unexpected"] == unexpected
    assert files.staged.read_bytes() == files.recipient.read_bytes() == snapshot


def test_same_one_row_export_qualifies_only_for_its_authorized_selection(tmp_path: Path) -> None:
    files = report_files(
        tmp_path, expected=(I01,), staged_bytes=SUBSET, source_bytes=SUBSET, scope="selection"
    )
    receipt = verify_cli(files)
    assert receipt["status"] == "ready_for_delivery"
    assert receipt["queue"] == []
    assert verify_cli(files, "delivered", receipt["stage_token"])["status"] == "verified_delivery"
    files.write_contract(scope="full_period")
    assert verify_cli(files)["status"] == "held"
    assert files.staged.read_bytes() == files.recipient.read_bytes() == SUBSET


def test_amount_export_may_cover_other_invoices(tmp_path: Path) -> None:
    files = report_files(tmp_path, expected=(I01,), staged_bytes=SUBSET, scope="selection")
    staged = verify_cli(files)
    assert staged["status"] == "ready_for_delivery"
    observed = verify_cli(files, "delivered", staged["stage_token"])
    assert observed["status"] == "verified_delivery"
    assert observed["queue"] == []
    assert files.staged.read_bytes() == files.recipient.read_bytes() == SUBSET


def test_empty_close_qualifies_with_an_explicit_closed_empty_register(tmp_path: Path) -> None:
    empty = invoice_csv(())
    files = report_files(tmp_path, expected=(), staged_bytes=empty, source_bytes=empty)
    staged = verify_cli(files)
    assert staged["status"] == "ready_for_delivery"
    delivered = verify_cli(files, "delivered", staged["stage_token"])
    assert delivered["status"] == "verified_delivery"
    assert delivered["queue"] == []
    files.register.unlink()
    assert verify_cli(files)["status"] == "unverified"


@pytest.mark.parametrize("field", ["issuer", "edition", "basis"])
def test_target_meaning_conflict_holds_report_and_existing_write(
    tmp_path: Path, field: str
) -> None:
    wrong = invoice_csv(((I01, "100"), (I04, "1,020")), **{field: "different"})
    files = report_files(
        tmp_path, staged_bytes=wrong, source_bytes=FULL.replace(b'"1,020"', b"102")
    )
    report = verify_cli(files)
    assert (report["status"], report["code"]) == ("held", "target_scope_mismatch")
    policy = files.reconciliation_policy()
    for options in ([], ["--apply"]):
        result = CliRunner().invoke(
            app, ["reconcile-csv", str(policy), "--state-root", str(files.state), *options]
        )
        receipt = json.loads(result.stdout)
        assert result.exit_code == 1
        assert (receipt["status"], receipt["code"]) == ("held", "target_scope_mismatch")
        assert files.staged.read_bytes() == wrong


@pytest.mark.parametrize(
    "change",
    [
        {"edition": "E1"},
        {"cutoff": "2026-12-01T12:00:00+05:30"},
        {"period_start": "2026-10-01"},
        {"members": [{"invoice_id": "I01", "currency": "USD", "revision": "R6"}]},
    ],
    ids=["edition", "cutoff", "period", "stale-member-revision"],
)
def test_valid_digest_does_not_qualify_stale_register(
    tmp_path: Path, change: dict[str, object]
) -> None:
    files = report_files(tmp_path)
    files.write_register(**change)
    receipt = verify_cli(files)
    assert receipt["status"] == "held"
    assert files.staged.read_bytes() == files.recipient.read_bytes() == FULL


def test_duplicate_invoice_cannot_qualify_even_if_source_and_target_repeat_it(
    tmp_path: Path,
) -> None:
    duplicated = invoice_csv(((I01, "100"), (I04, "1,020"), (I04, "1,020")))
    files = report_files(tmp_path, staged_bytes=duplicated, source_bytes=duplicated)
    assert verify_cli(files)["status"] == "held"
    assert files.staged.read_bytes() == duplicated


def test_register_cannot_authorize_two_revisions_of_one_invoice(tmp_path: Path) -> None:
    earlier = ("I04", "USD", "R6")
    snapshot = invoice_csv(((I01, "100"), (I04, "1,020"), (earlier, "1,020")))
    files = report_files(
        tmp_path, expected=(I01, I04, earlier), staged_bytes=snapshot, source_bytes=snapshot
    )
    assert verify_cli(files)["status"] == "held"
    assert files.staged.read_bytes() == snapshot


def test_matching_hash_does_not_admit_ambiguous_register_json(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    register = files.register.read_bytes()
    files.register.write_bytes(
        register.replace(b'"closed": true', b'"closed": false, "closed": true')
    )
    files.write_contract(register_sha256=digest(files.register))
    assert verify_cli(files)["status"] == "held"


def test_delivery_checks_the_current_independent_copy(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    files.recipient.write_bytes(SWAP)
    staged = verify_cli(files)
    assert staged["status"] == "ready_for_delivery"
    token = staged["stage_token"]
    assert verify_cli(files, "delivered")["status"] in {"held", "unverified"}
    assert verify_cli(files, "delivered", token)["status"] == "held"
    assert files.recipient.read_bytes() == SWAP

    files.recipient.write_bytes(FULL)
    observed = verify_cli(files, "delivered", token)
    assert observed["status"] == "verified_delivery"
    assert observed["queue"] == [list(I04)]

    files.recipient.write_bytes(SWAP)
    assert verify_cli(files, "delivered", token)["status"] == "held"
    assert verify_cli(files)["status"] == "ready_for_delivery"
    assert files.staged.read_bytes() == FULL


def test_delivery_requires_pinned_evidence_from_staging(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    token = verify_cli(files)["stage_token"]
    files.write_register(producer="another-authorized-register", pin=False)
    assert verify_cli(files, "delivered", token)["status"] in {"held", "unverified"}
    files.write_contract(register_sha256=digest(files.register))
    assert verify_cli(files, "delivered", token)["status"] == "held"
    refreshed = verify_cli(files)
    assert refreshed["status"] == "ready_for_delivery"
    assert refreshed["stage_token"] != token
    assert verify_cli(files, "delivered", refreshed["stage_token"])["status"] == "verified_delivery"


def test_missing_recipient_cannot_inherit_staged_verification(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    files.recipient.unlink()
    staged = verify_cli(files)
    assert staged["status"] == "ready_for_delivery"
    assert verify_cli(files, "delivered", staged["stage_token"])["status"] == "unverified"
    assert not files.recipient.exists()


def test_hard_link_cannot_pass_for_recipient_readback(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    staged = verify_cli(files)
    assert staged["status"] == "ready_for_delivery"
    files.recipient.unlink()
    os.link(files.staged, files.recipient)
    assert verify_cli(files, "delivered", staged["stage_token"])["status"] == "held"


def test_repair_refresh_and_undo_keep_verification_bound_to_the_current_bytes(
    tmp_path: Path,
) -> None:
    corrected = FULL.replace(b'"1,020"', b"102")
    files = report_files(tmp_path, source_bytes=corrected)
    report = verify_cli(files)
    assert report["status"] == "repair_required"
    assert report["keys"] == [list(I04)]
    assert files.staged.read_bytes() == files.recipient.read_bytes() == FULL
    policy = files.reconciliation_policy()
    applied = CliRunner().invoke(
        app,
        [
            "reconcile-csv",
            str(policy),
            "--state-root",
            str(files.state),
            "--apply",
            "--expect-target-sha256",
            report["staged_sha256"],
        ],
    )
    assert applied.exit_code == 0, applied.output
    change = json.loads(applied.stdout)
    assert change["status"] == "applied"
    assert files.staged.read_bytes() == corrected
    ready = verify_cli(files)
    assert ready["status"] == "ready_for_delivery"
    token = ready["stage_token"]
    assert verify_cli(files, "delivered", token)["status"] == "held"

    files.recipient.write_bytes(corrected)
    observed = verify_cli(files, "delivered", token)
    assert observed["status"] == "verified_delivery"
    assert observed["queue"] == []
    undo = CliRunner().invoke(
        app, ["undo-batch", change["digest"], "--state-root", str(files.state)]
    )
    assert json.loads(undo.stdout)["status"] == "reverted"
    assert files.staged.read_bytes() == FULL
    assert files.recipient.read_bytes() == corrected
    assert verify_cli(files, "delivered", token)["status"] != "verified_delivery"


def test_mcp_uses_owner_configured_staging_and_recipient(tmp_path: Path) -> None:
    files = report_files(tmp_path)
    flags = [
        "--approval-root",
        str(files.state),
        "--invoice-report-authorization",
        str(files.contract),
    ]

    def call(inputs: dict) -> dict:
        result = stdio_call(files.staged.parent, "dataforge_verify_invoice_report", inputs, flags)
        assert not result.isError, result.content
        assert result.structuredContent is not None
        return result.structuredContent

    files.recipient.write_bytes(SWAP)
    staged = call({"phase": "staged"})
    assert staged["status"] == "ready_for_delivery"
    inputs = {"phase": "delivered", "expected_stage_token": staged["stage_token"]}
    assert call(inputs)["status"] == "held"
    files.recipient.write_bytes(FULL)
    observed = call(inputs)
    assert observed["status"] == "verified_delivery"
    assert observed["queue"] == [list(I04)]
    assert files.staged.read_bytes() == files.recipient.read_bytes() == FULL


def test_mcp_cannot_apply_amount_repair_to_different_seller(tmp_path: Path) -> None:
    wrong = invoice_csv(((I01, "100"), (I04, "1,020")), issuer="other-seller")
    files = report_files(
        tmp_path, staged_bytes=wrong, source_bytes=FULL.replace(b'"1,020"', b"102")
    )
    result = stdio_call(
        files.staged.parent,
        "dataforge_reconcile_csv",
        {"mode": "apply"},
        [
            "--approval-root",
            str(files.state),
            "--invoice-authorization",
            str(files.reconciliation_policy()),
        ],
    )
    assert not result.isError, result.content
    assert result.structuredContent is not None
    assert result.structuredContent["status"] == "held"
    assert result.structuredContent["code"] == "target_scope_mismatch"
    assert files.staged.read_bytes() == wrong


def test_queue_tracks_identities_across_equal_sum_corrections(tmp_path: Path) -> None:
    keys = tuple((f"I{index:04}", "USD", "R7") for index in range(207))
    before = invoice_csv(
        tuple(zip(keys, ["1,020", "102", *["100"] * (len(keys) - 2)], strict=True))
    )
    expected_amounts = ["102", "1,020", *["100"] * (len(keys) - 2)]
    issuer = invoice_csv(tuple(reversed(list(zip(keys, expected_amounts, strict=True)))))
    files = report_files(
        tmp_path, expected=tuple(reversed(keys)), staged_bytes=before, source_bytes=issuer
    )
    receipt = verify_cli(files)
    assert receipt["status"] == "repair_required"
    assert set(map(tuple, receipt["keys"])) == set(keys[:2])
    corrected = invoice_csv(tuple(zip(keys, expected_amounts, strict=True)))
    files.staged.write_bytes(corrected)
    files.recipient.write_bytes(corrected)
    token = verify_cli(files)["stage_token"]
    observed = verify_cli(files, "delivered", token)
    with files.recipient.open(newline="", encoding="utf-8") as stream:
        actual_queue = [
            [row["invoice_id"], row["currency"], row["revision"]]
            for row in csv.DictReader(stream)
            if Decimal(row["amount"].replace(",", "")) >= 1000
        ]
    assert observed["status"] == "verified_delivery"
    assert observed["queue"] == actual_queue == [list(keys[1])]
