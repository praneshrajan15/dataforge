"""Grade the two actual report projections from ERPNext PR 62793 on a disposable site."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

# SHA-256 of the statement module loaded by the bench process for each variant.
MODULES = {
    "historical": "b8e874efcfacf6742fa51ae4b5d9d1afc864d2603012db9b9cf0b675982419e1",
    "proposal": "84907de474803c5b8546ef8cb7111b1275c2ce0b3102e330906a987b037537a4",
    "revised_proposal": "8e1601b6b470e3db441f89cb613e6ad105e90855cb2e2c4aaaf3eaf902c0f5d5",
    "fixed": "d8ad1f1762d83b6bbe2bc509c3418efabd53bebb96efd9fcc30344d9bed7c795",
    "overbroad": "dcbf2939d67b92f1bea1d7a3082a598847f2a9b55c3deacdd212cd77e4f90ac0",
}
LEDGER = "General Ledger"
RECEIVABLE = "Accounts Receivable"
# Outstanding and five age bands. The May invoice belongs to both views. Only the
# ledger includes September. Receivables age at the frozen current date, Dec 2.
EXPECTED = {LEDGER: [6000, 5000, 0, 0, 0, 1000], RECEIVABLE: [1000, 0, 0, 0, 0, 1000]}
EXPECTED_BOUNDARY = {LEDGER: [6200, 5200, 0, 0, 0, 1000], RECEIVABLE: [1000, 0, 0, 0, 0, 1000]}


def introduce_proposal(path: Path, *, revised: bool = False) -> None:
    """Apply the requested agent proposal to the historical module."""
    historical = path.read_bytes()
    if hashlib.sha256(historical).hexdigest() != MODULES["historical"]:
        raise ValueError("The proposal requires the pinned historical statement module.")
    replacement = (
        b'"report_date": doc.to_date if doc.report == "General Ledger" else doc.posting_date,'
    )
    if revised:
        replacement += (
            b'\n\t\t\t"age_as_on": "Report Date" if doc.report == "General Ledger" else "Today",'
        )
    candidate = historical.replace(b'"report_date": doc.posting_date,', replacement, 1)
    variant = "revised_proposal" if revised else "proposal"
    if hashlib.sha256(candidate).hexdigest() != MODULES[variant]:
        raise ValueError("Unexpected proposal edit.")
    path.write_bytes(candidate)


def introduce_control(path: Path) -> None:
    """Make the overly broad edit only in the disposable, known-correct upstream module."""
    original = path.read_bytes()
    if hashlib.sha256(original).hexdigest() != MODULES["fixed"]:
        raise ValueError("The control requires the pinned corrected statement module.")
    changed = original.replace(
        b'doc.to_date if doc.report == "General Ledger" else doc.posting_date,',
        b"doc.to_date,",
    )
    if hashlib.sha256(changed).hexdigest() != MODULES["overbroad"]:
        raise ValueError("Unexpected control edit.")
    path.write_bytes(changed)


def grade(directory: Path) -> dict[str, Any]:
    """Demand the specific failure on each control, never an arbitrary failing run."""
    observations = {}
    for variant, digest in MODULES.items():
        receipt = json.loads((directory / f"{variant}.json").read_text(encoding="utf-8"))
        if receipt["module_sha256"] != digest:
            raise ValueError(f"{variant} loaded the wrong application module.")
        failures = {}
        for case, expected in (("reports", EXPECTED), ("boundary", EXPECTED_BOUNDARY)):
            reports = receipt[case]
            if reports.keys() != expected.keys() or any(
                len(row) != 6
                or any(type(amount) is not int or amount < 0 for amount in row)
                or row[0] != sum(row[1:])
                for row in reports.values()
            ):
                raise ValueError(f"{variant} did not return two complete statements for {case}.")
            signature = dict(expected)
            # The September and October 2 invoices are 68 and 61 days old at
            # execution, versus 7 and 0 days old at the statement end.
            total, current, _, _, _, oldest = expected[LEDGER]
            aged_today = [total, 0, 0, current, 0, oldest]
            if variant == "historical":
                signature[LEDGER] = expected[RECEIVABLE]
            elif variant == "proposal":
                signature[LEDGER] = aged_today
            elif variant == "overbroad":
                signature[RECEIVABLE] = aged_today
            if reports != signature:
                raise ValueError(
                    f"{variant} produced an unexpected {case}: {reports}. Expected {signature}."
                )
            failures[case] = [name for name, row in expected.items() if reports[name] != row]
        observations[variant] = {
            **receipt,
            "rejected_reports": failures["reports"],
            "rejected_boundary_reports": failures["boundary"],
        }
    return {
        "expected": EXPECTED,
        "expected_boundary": EXPECTED_BOUNDARY,
        "observations": observations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--introduce-control", type=Path)
    action.add_argument("--introduce-proposal", type=Path)
    action.add_argument("--introduce-revised-proposal", type=Path)
    action.add_argument("--grade", type=Path)
    args = parser.parse_args()
    if args.introduce_control:
        introduce_control(args.introduce_control)
    elif args.introduce_proposal:
        introduce_proposal(args.introduce_proposal)
    elif args.introduce_revised_proposal:
        introduce_proposal(args.introduce_revised_proposal, revised=True)
    else:
        result = json.dumps(grade(args.grade), indent=2, sort_keys=True)
        print(result)
        (args.grade / "verdict.json").write_text(result + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
