"""Compare native invoice report checks with the approved report contract."""

from pathlib import Path
from shutil import copyfile

import pytest
from test_invoice_report import (
    FULL,
    I01,
    I04,
    I99,
    SUBSET,
    SWAP,
    invoice_csv,
    report_files,
    verify_cli,
)

from scripts.ci.invoice_report_sqlite import check


@pytest.mark.parametrize(
    ("stage", "source", "members", "scope", "status", "queue"),
    [
        (FULL, FULL, (I01, I04), "full_period", "ready_for_delivery", [I04]),
        (SUBSET, FULL, (I01, I04), "full_period", "held", None),
        (SUBSET, SUBSET, (I01, I04), "full_period", "held", None),
        (SUBSET, SUBSET, (I01,), "selection", "ready_for_delivery", []),
        (SWAP, SWAP, (I01, I04), "full_period", "held", None),
        (invoice_csv(()), FULL, (), "full_period", "ready_for_delivery", []),
    ],
)
def test_sqlite_uses_expected_report_population(
    tmp_path, stage, source, members, scope, status, queue
):
    files = report_files(
        tmp_path, expected=members, staged_bytes=stage, source_bytes=source, scope=scope
    )
    result = check(files.contract)
    assert result["status"] == status
    assert result.get("queue") == queue
    if stage == SWAP:
        assert result["missing"] == [I04]
        assert result["unexpected"] == [I99]
    assert files.staged.read_bytes() == stage
    assert files.source.read_bytes() == source
    receipt = verify_cli(files)
    assert receipt["status"] == status
    if queue is not None:
        assert receipt["queue"] == [list(key) for key in queue]


def test_sqlite_readback_after_correction_refresh_and_recovery(tmp_path: Path) -> None:
    corrected = invoice_csv(((I01, "100"), (I04, "102")))
    files = report_files(tmp_path, source_bytes=corrected)
    discrepancy = check(files.contract)
    assert discrepancy == {"status": "repair_required", "keys": [I04]}

    # A native operator can take a byte backup and edit the one witnessed issue.
    backup = tmp_path / "before.csv"
    copyfile(files.staged, backup)
    prior = backup.read_bytes()
    assert prior.count(b'"1,020"') == 1
    files.staged.write_bytes(prior.replace(b'"1,020"', b"102"))
    ready = check(files.contract)
    assert ready["status"] == "ready_for_delivery"
    assert ready["queue"] == []
    native_token = ready["stage_token"]
    approved = ready["staged_sha256"]
    assert files.staged.read_bytes() == corrected
    assert check(files.contract, stage_token=native_token)["status"] == "held"

    copyfile(files.staged, files.recipient)
    verified = check(files.contract, stage_token=native_token)
    assert verified["status"] == "verified_delivery"
    assert verified["queue"] == []
    assert verified["recipient_sha256"] == approved
    token = verify_cli(files)["stage_token"]
    assert verify_cli(files, "delivered", token)["recipient_sha256"] == approved

    copyfile(backup, files.staged)
    assert check(files.contract, stage_token=native_token)["status"] == "held"
    assert files.staged.read_bytes() == prior
    assert files.recipient.read_bytes() == corrected
    assert verify_cli(files, "delivered", token)["status"] != "verified_delivery"
    copyfile(backup, files.recipient)
    assert files.recipient.read_bytes() == prior
    assert check(files.contract, stage_token=native_token)["status"] == "held"
    assert check(files.contract) == discrepancy
