"""Compare synthetic billing CSVs with a native SQLite reconciliation procedure."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

KEY = ("invoice_id", "currency", "revision")
SCOPE = ("report_id", "scope", "issuer", "edition", "period_start", "period_end", "cutoff")
MONEY = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
BASIS = "gross_total_usd_major"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _records(contents: bytes, policy: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    reader = csv.DictReader(io.StringIO(contents.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    required = {*KEY, "amount", "issuer", "edition", "amount_basis"}
    if len(header) != len(set(header)) or not required.issubset(header):
        raise ValueError("Invalid amount CSV headers.")
    records = []
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Invalid amount CSV record width.")
        if (row["issuer"], row["edition"], row["amount_basis"]) != (
            policy["issuer"],
            policy["edition"],
            BASIS,
        ):
            raise ValueError("Issuer, edition or amount basis differs from the request.")
        invoice, currency, revision = (row[name] for name in KEY)
        if not invoice.strip() or currency != "USD" or not revision.strip():
            raise ValueError("Expected a complete USD invoice identity.")
        if not MONEY.fullmatch(row["amount"]):
            raise ValueError("Expected an exact nonnegative major-unit amount.")
        amount = Decimal(row["amount"].replace(",", ""))
        records.append((invoice, currency, revision, format(amount, ".2f")))
    return records


def _compare(
    members: list[tuple[str, str, str]],
    issuer: list[tuple[str, str, str, str]],
    observed: list[tuple[str, str, str, str]],
) -> dict[str, Any]:
    with closing(sqlite3.connect(":memory:")) as database:
        for name, data in (("expected", members), ("issuer", issuer), ("observed", observed)):
            columns = "invoice TEXT, currency TEXT, revision TEXT"
            amount_column = ", amount TEXT" if name != "expected" else ""
            identity = "invoice, currency" if name == "expected" else "invoice, currency, revision"
            placeholders = "?, ?, ?, ?" if amount_column else "?, ?, ?"
            database.execute(
                f"CREATE TABLE {name} ({columns}{amount_column}, PRIMARY KEY ({identity}))"
            )
            database.executemany(f"INSERT INTO {name} VALUES ({placeholders})", data)
        missing = database.execute("""
            SELECT * FROM expected EXCEPT SELECT invoice, currency, revision FROM observed
            ORDER BY 1, 2, 3
            """).fetchall()
        unexpected = database.execute("""
            SELECT invoice, currency, revision FROM observed EXCEPT SELECT * FROM expected
            ORDER BY 1, 2, 3
            """).fetchall()
        no_amount = database.execute("""
            SELECT * FROM expected EXCEPT SELECT invoice, currency, revision FROM issuer
            ORDER BY 1, 2, 3
            """).fetchall()
        if missing or unexpected or no_amount:
            return {
                "status": "held",
                "missing": missing,
                "unexpected": unexpected,
                "missing_amount": no_amount,
            }
        mismatched = database.execute("""
            SELECT invoice, currency, revision FROM observed
            WHERE amount <> (SELECT amount FROM issuer WHERE issuer.invoice = observed.invoice
                AND issuer.currency = observed.currency AND issuer.revision = observed.revision)
            ORDER BY 1, 2, 3
            """).fetchall()
        if mismatched:
            return {"status": "repair_required", "keys": mismatched}
        rows = database.execute("SELECT * FROM observed ORDER BY 1, 2, 3")
        return {"queue": [row[:3] for row in rows if Decimal(row[3]) >= 1000]}


def check(contract: Path, *, stage_token: str | None = None) -> dict[str, Any]:
    """Check a disposable stage or reopen the recipient against a saved evidence hash."""
    try:
        contract_bytes = contract.read_bytes()
        policy = json.loads(contract_bytes)
        if policy["version"] != "invoice_csv_report_v1" or policy["amount_basis"] != BASIS:
            raise ValueError("Unsupported report format or amount basis.")
        if policy["scope"] not in {"full_period", "selection"}:
            raise ValueError("Unsupported report population scope.")
        cutoff = datetime.fromisoformat(policy["cutoff"])
        start = date.fromisoformat(policy["period_start"])
        end = date.fromisoformat(policy["period_end"])
        if cutoff.tzinfo is None or not start < end <= cutoff.date():
            raise ValueError("Invalid reporting period or cutoff.")
        roster_bytes = Path(policy["register"]).read_bytes()
        issuer_bytes = Path(policy["source"]).read_bytes()
        if _digest(roster_bytes) != policy["register_sha256"]:
            raise ValueError("The register hash differs from the request.")
        if _digest(issuer_bytes) != policy["source_sha256"]:
            raise ValueError("The issuer hash differs from the request.")
        roster = json.loads(roster_bytes)
        if (
            any(roster[name] != policy[name] for name in SCOPE)
            or roster["closed"] is not True
            or not roster["producer"].strip()
        ):
            raise ValueError("The register does not attest to the requested closed population.")
        members = [(entry[KEY[0]], entry[KEY[1]], entry[KEY[2]]) for entry in roster["members"]]
        if any(
            not identity.strip() or currency != "USD" or not revision.strip()
            for identity, currency, revision in members
        ):
            raise ValueError("Invalid register identity.")
        staged = Path(policy["staged"])
        data = staged.read_bytes()
        approved_sha256 = _digest(data)
        evidence = (contract_bytes, roster_bytes, issuer_bytes, data)
        current_token = _digest("".join(_digest(payload) for payload in evidence).encode("ascii"))
        if stage_token is not None:
            if stage_token != current_token:
                raise ValueError("Stage or report evidence differs from the approved snapshot.")
            recipient = Path(policy["recipient"])
            if recipient.samefile(staged):
                raise ValueError("The recipient refers to the staged file.")
            received = recipient.read_bytes()
            if _digest(received) != approved_sha256:
                raise ValueError("Recipient differs from the approved bytes.")
            data = received
        result = _compare(members, _records(issuer_bytes, policy), _records(data, policy))
        if "status" in result:
            return result
        if stage_token is None:
            return {
                **result,
                "status": "ready_for_delivery",
                "staged_sha256": approved_sha256,
                "stage_token": current_token,
            }
        return {**result, "status": "verified_delivery", "recipient_sha256": _digest(data)}
    except OSError as exc:
        return {"status": "unverified", "reason": str(exc)}
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        csv.Error,
        sqlite3.IntegrityError,
    ) as exc:
        return {"status": "held", "reason": str(exc)}


def main() -> int:
    """Emit the native check result for a synthetic comparison."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path)
    parser.add_argument("--stage-token")
    args = parser.parse_args()
    result = check(args.contract, stage_token=args.stage_token)
    print(json.dumps(result))
    return int(result["status"] not in {"ready_for_delivery", "verified_delivery"})


if __name__ == "__main__":
    raise SystemExit(main())
