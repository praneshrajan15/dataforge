"""Prepare a fully verified private candidate through the standard mutation engine."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dataforge.cli.emit import attest_result
from dataforge.engine.repair import ExternalFix, VerifyAndApplyRequest, verify_and_apply
from dataforge.transactions.log import (
    TransactionAuditVerdict,
    load_transaction,
    transaction_log_path_for,
    verify_transaction_log,
)
from dataforge.transactions.revert import revert_transaction
from dataforge.verifier.schema import Schema

from .contract import Contract, Hold, reconcile
from .receiver import parse


@dataclass(frozen=True)
class Staged:
    """Evidence for a private candidate. Publication is a separate operation."""

    txn: str
    body: bytes
    attestation: dict[str, Any]


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def stage(directory: Path, policy: Contract, original: bytes, source: bytes) -> Staged:
    """Stage exactly one revision per private work directory. Refuse partial admission."""
    decision = reconcile(policy, original, source)
    if not decision.edits:
        raise Hold("No change required")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory.resolve() / "candidate.csv"
    with target.open("xb") as temp:
        temp.write(original)
    proposals = [
        ExternalFix(
            where={"series": s, "period": p},
            column="value",
            expected_old_value=str(before),
            new_value=str(after),
        )
        for (s, p), (before, after) in decision.edits.items()
    ]
    check = VerifyAndApplyRequest(
        source_path=target,
        schema=Schema(columns={"value": "int"}),
        fixes=proposals,
        confirm_untrusted_write=True,
        proposer="report-contract",
    )
    preview = verify_and_apply(check)
    if (
        preview.receipt.fixes_count != len(proposals)
        or preview.receipt.independent_verification != "agreed"
        or preview.receipt.source_sha256 != digest(original)
    ):
        raise Hold("Incomplete independent preflight")
    result = verify_and_apply(check.model_copy(update={"mode": "apply"}))
    receipt = result.receipt
    body = target.read_bytes()
    rows = parse(body)
    if (
        not receipt.applied
        or not receipt.txn_id
        or receipt.fixes_count != len(proposals)
        or receipt.source_sha256 != digest(original)
        or receipt.post_sha256 != digest(body)
        or receipt.independent_verification != "agreed"
        or rows != decision.values
        or list(rows) != list(parse(original))
    ):
        raise Hold("Incomplete staged result")
    _audit(directory, receipt.txn_id)
    statement = attest_result(result, source_path=target, schema_path=None)
    if "attestation" not in statement:
        raise Hold("Candidate lacks portable evidence")
    return Staged(receipt.txn_id, body, statement)


def _audit(directory: Path, txn: str) -> None:
    if not re.fullmatch(r"txn-\d{4}-\d{2}-\d{2}-[a-f0-9]{6}", txn):
        raise Hold("Invalid transaction")
    path = directory.resolve() / "candidate.csv"
    log = transaction_log_path_for(path, txn)
    audit = verify_transaction_log(txn, log_path=log)
    if audit.verdict != TransactionAuditVerdict.VERIFIED:
        raise Hold("Invalid transaction chain")
    record = load_transaction(log)
    if record.source_path != str(path) or path.is_symlink() or record.txn_id != txn:
        raise Hold("Mismatched recovery path")


def restore(directory: Path, txn: str) -> bytes:
    """Restore the uncontested private candidate and verify the exact original bytes."""
    _audit(directory, txn)
    record = revert_transaction(txn, search_root=directory)
    data = (directory / "candidate.csv").read_bytes()
    if digest(data) != record.source_sha256:
        raise Hold("Restoration differs from issued edition")
    return data
