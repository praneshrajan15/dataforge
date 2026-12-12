"""Determine which installment balances are forced by a closed payment ledger.

All amounts are integer paise. The operator supplies the complete set of surviving
payment references for one invoice. This module never authenticates or edits the source.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

import z3  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from dataforge.invoice_reconciliation import _unique_object
from dataforge.repairers.base import ProposedFix
from dataforge.safety.filter import SafetyContext, SafetyFilter, SafetyVerdict
from dataforge.transactions.txn import CellFix

Name = Annotated[
    str, StringConstraints(min_length=1, max_length=160, pattern=r"^\S(?:[^\r\n]*\S)?$")
]
Money = Annotated[int, Field(ge=0, le=10**15)]
PositiveMoney = Annotated[Money, Field(gt=0)]


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Term(_Record):
    """One uniquely named scheduled obligation and its currently stored projection."""

    term: Name
    amount: PositiveMoney
    paid: Money
    due: Money


class Payment(_Record):
    """An active payment reference row, optionally missing the term attribution."""

    reference: Name
    term: Name | None
    amount: PositiveMoney


class Snapshot(_Record):
    """One submitted invoice, with no currency conversions, returns or discounts."""

    version: Literal["payment_schedule_v1"]
    company: Name
    doctype: Literal["Sales Invoice", "Purchase Invoice"]
    invoice: Name
    currency: Literal["INR"]
    complete: bool
    gross: PositiveMoney
    ledger_due: Money
    invoice_due: Money
    terms: list[Term] = Field(min_length=1, max_length=64)
    payments: list[Payment] = Field(max_length=1024)

    def digest(self) -> str:
        """Bind the preview to the entire evidence snapshot, including the original schedule."""
        payload = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


class Change(_Record):
    """Only the two derived balances of this term may change."""

    term: str
    old_paid: int
    old_due: int
    paid: int
    due: int


class Decision(_Record):
    """A conditional finding. A hold never includes an actionable edit."""

    status: Literal["repair", "confirmed", "held"]
    code: str
    reason: str
    snapshot_sha256: str | None = None
    due: dict[str, int] = Field(default_factory=dict)
    changes: list[Change] = Field(default_factory=list)
    witnesses: list[dict[str, int]] = Field(default_factory=list)
    missing_references: list[str] = Field(default_factory=list)


def parse_snapshot(payload: bytes) -> Snapshot:
    """Reject duplicate JSON keys and bound the per-invoice input."""
    if len(payload) > 1_048_576:
        raise ValueError("Snapshot exceeds one MiB.")
    return Snapshot.model_validate(
        json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_object)
    )


def _guard(changes: list[Change]) -> bool:
    gate, context = SafetyFilter(), SafetyContext()
    fixes = [
        ProposedFix(
            fix=CellFix(
                row=i,
                column=field,
                old_value=str(getattr(change, "old_" + field)),
                new_value=str(getattr(change, field)),
                detector_id="payment_schedule",
            ),
            reason="Reconstruct an installment from surviving payment references.",
            confidence=1.0,
            provenance="deterministic",
        )
        for i, change in enumerate(changes)
        for field in ("paid", "due")
    ]
    return (
        all(gate.evaluate(fix, None, context).verdict == SafetyVerdict.ALLOW for fix in fixes)
        and gate.evaluate_batch(fixes, context).verdict == SafetyVerdict.ALLOW
    )


def _check_projection(snapshot: Snapshot, due: dict[str, int]) -> bool:
    """Independently prove existence and absence of a different balance vector.

    A payment without a term may be split in whole paise over any terms. An
    alternative assignment to vouchers with the SAME balances is harmless here.
    """
    ctx = z3.Context()
    solver = z3.Solver(ctx=ctx)
    solver.set(timeout=2000)
    balances = [z3.Int(f"due_{i}", ctx=ctx) for i in range(len(snapshot.terms))]
    for term, variable in zip(snapshot.terms, balances, strict=True):
        allocated = sum(p.amount for p in snapshot.payments if p.term == term.term)
        solver.add(variable >= 0, variable + allocated <= term.amount)
    solver.add(z3.Sum(balances) == snapshot.ledger_due)
    solver.add(z3.Sum(balances) + sum(p.amount for p in snapshot.payments) == snapshot.gross)
    if solver.check() != z3.sat:
        return False
    solver.add(z3.Or([v != due[t.term] for t, v in zip(snapshot.terms, balances, strict=True)]))
    return bool(solver.check() == z3.unsat)


def inspect_payment_schedule(snapshot: Snapshot) -> Decision:
    """Recover the unique balance vector, or exhibit why the evidence cannot authorize it."""
    digest = snapshot.digest()

    def hold(code: str, reason: str) -> Decision:
        return Decision(status="held", code=code, reason=reason, snapshot_sha256=digest)

    if not snapshot.complete:
        return hold("incomplete", "Obtain the full ledger and active references before deciding.")
    remaining = {t.term: t.amount for t in snapshot.terms}
    if len(remaining) != len(snapshot.terms) or len(
        {p.reference for p in snapshot.payments}
    ) != len(snapshot.payments):
        return hold("duplicate_identity", "Disambiguate the repeated term or payment row.")
    if (
        sum(remaining.values()) != snapshot.gross
        or snapshot.invoice_due != snapshot.ledger_due
        or snapshot.gross - sum(p.amount for p in snapshot.payments) != snapshot.ledger_due
        or any(t.paid + t.due != t.amount for t in snapshot.terms)
    ):
        return hold(
            "contradiction", "Check the ledger, invoice, term totals and surviving payments."
        )

    missing = []
    for payment in snapshot.payments:
        if payment.term is None:
            missing.append(payment.reference)
        elif payment.term not in remaining or payment.amount > remaining[payment.term]:
            return hold(
                "invalid_allocation", "An allocation exceeds or names an unknown installment."
            )
        else:
            remaining[payment.term] -= payment.amount

    # Opposite greedy fills attain opposite extremes of a box intersected
    # with a sum constraint. If they agree, every feasible balance agrees.
    def fill(order: list[str]) -> dict[str, int]:
        amount = sum(remaining.values()) - snapshot.ledger_due
        due = remaining.copy()
        for name in order:
            used = min(amount, due[name])
            due[name] -= used
            amount -= used
        return due

    due, alternative = fill(list(remaining)), fill(list(reversed(remaining)))
    if due != alternative:
        return Decision(
            status="held",
            code="ambiguous",
            reason="Recover the installment allocation for the listed payment references.",
            snapshot_sha256=digest,
            witnesses=[due, alternative],
            missing_references=missing,
        )
    changes = [
        Change(
            term=t.term,
            old_paid=t.paid,
            old_due=t.due,
            paid=t.amount - due[t.term],
            due=due[t.term],
        )
        for t in snapshot.terms
        if t.due != due[t.term]
    ]
    if changes and not _guard(changes):
        return hold("safety_gate", "The safety policy did not allow the proposed changes.")
    try:
        proven = _check_projection(snapshot, due)
    except z3.Z3Exception:
        proven = False
    if not proven:
        return hold("unverified", "The independent check did not establish a unique allocation.")
    return Decision(
        status="repair" if changes else "confirmed",
        code="unique" if changes else "matches",
        reason="The ledger and surviving allocations determine every installment.",
        snapshot_sha256=digest,
        due=due,
        changes=changes,
    )
