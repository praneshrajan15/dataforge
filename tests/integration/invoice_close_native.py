"""Apply and undo a native correction on the canonical synthetic close CSV."""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from invoice_report_sqlite import check

InvoiceKey = tuple[str, str, str]


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _rows(payload: bytes) -> tuple[list[str], list[dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    return header, list(reader)


def _serialize(header: list[str], rows: list[dict[str, str]], *, with_bom: bool) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=header)
    writer.writeheader()
    writer.writerows(rows)
    return (codecs.BOM_UTF8 if with_bom else b"") + buffer.getvalue().encode("utf-8")


def _key(row: dict[str, str]) -> InvoiceKey:
    return row["invoice_id"], row["currency"], row["revision"]


def _replace(path: Path, expected: bytes, replacement: bytes) -> None:
    # Match the synthetic comparison's cooperating-writer premise. A second
    # check guards against stale input immediately before the atomic rename.
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        scratch = Path(stream.name)
        try:
            stream.write(replacement)
            stream.close()
            if path.read_bytes() != expected:
                raise ValueError("The staged CSV changed before the native write.")
            os.replace(scratch, path)
        finally:
            scratch.unlink(missing_ok=True)
    if path.read_bytes() != replacement:
        raise ValueError("The staged CSV failed native readback.")


def apply_native(
    contract: Path,
    before_sha256: str,
    changed_keys: tuple[InvoiceKey, ...],
    backup: Path,
) -> str:
    """Check frozen authority and write only the witnessed gross amount cells."""
    policy_bytes = contract.read_bytes()
    policy = json.loads(policy_bytes)
    source = Path(policy["source"])
    stage = Path(policy["staged"])
    before = stage.read_bytes()
    if stage.samefile(backup) or _digest(before) != before_sha256 or backup.read_bytes() != before:
        raise ValueError(
            "The native repair needs the approved snapshot and an exact separate backup."
        )
    issuer_bytes = source.read_bytes()
    if _digest(issuer_bytes) != policy["source_sha256"]:
        raise ValueError("The issuer lookup differs from the approved digest.")

    outcome = check(contract)
    if outcome.get("status") != "repair_required" or tuple(outcome["keys"]) != changed_keys:
        raise ValueError("Native reconciliation did not confirm the requested amount changes.")

    columns, rows = _rows(before)
    with_bom = before.startswith(codecs.BOM_UTF8)
    if _serialize(columns, rows, with_bom=with_bom) != before:
        raise ValueError("Native repair expects the canonical synthetic CSV representation.")
    _, issuer_rows = _rows(issuer_bytes)
    correction = {_key(row): row["amount"] for row in issuer_rows if _key(row) in changed_keys}
    for row in rows:
        key = _key(row)
        if key in correction:
            row["amount"] = correction[key]

    register = Path(policy["register"])
    if (
        contract.read_bytes() != policy_bytes
        or source.read_bytes() != issuer_bytes
        or _digest(register.read_bytes()) != policy["register_sha256"]
    ):
        raise ValueError("The native repair evidence changed before writing.")
    result = _serialize(columns, rows, with_bom=with_bom)
    _replace(stage, before, result)
    return _digest(result)


def undo_native(stage: Path, backup: Path, *, original_sha256: str, applied_sha256: str) -> None:
    """Restore the original bytes when both the backup and applied snapshot still match."""
    current = stage.read_bytes()
    original = backup.read_bytes()
    if _digest(current) != applied_sha256 or _digest(original) != original_sha256:
        raise ValueError("The applied snapshot or native backup changed. Review before restoring.")
    _replace(stage, current, original)
