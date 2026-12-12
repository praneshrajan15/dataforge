"""Bounded decision on one synthetic Actual purchase. A decision grants no write access.

A downloaded ID can survive a manual copy. Source records must have been captured
at import, before either client edited the row. Callers authenticate those records.
V1 covers the split and memo only. V2 additionally tracks the local payee assigned
to each parent. The bank description is never a substitute for that assignment.
The caller must capture an explicit selection in the editor independently of the
current row. A new local ID and name can also come from an automatic alias rule.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import date
from typing import Annotated, Any, Literal, Self

import z3  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from dataforge.invoice_reconciliation import _unique_object
from dataforge.repairers.base import ProposedFix
from dataforge.safety.filter import SafetyContext, SafetyFilter, SafetyVerdict
from dataforge.transactions.txn import CellFix

Key = Annotated[
    str, StringConstraints(min_length=1, max_length=192, pattern=r"^\S(?:[^\r\n]*\S)?$")
]
Note = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
Cents = Annotated[int, Field(ge=-(10**12), le=-1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Source(Record):
    account: Key
    connection: Key
    provider_id: Key
    date: Key
    amount: Cents
    payee: Key
    currency: Literal["USD"]
    posted: bool


class Split(Record):
    id: Key
    category: Key
    amount: Cents
    notes: Note | None


class Purchase(Record):
    id: Key
    source: Source
    amount: Cents
    notes: Note | None
    category: Key | None
    splits: list[Split] = Field(max_length=32)
    protected: bool
    bank_data: bool


class Origin(Record):
    row: Key
    source: Source
    initial_notes: Note | None
    initial_category: Key | None


class Payee(Record):
    id: Key
    name: Key


class PayeePurchase(Purchase):
    local_payee: Payee | None = None
    payee_choice: Payee | None = None
    # Only include children observed inheriting this assignment at creation
    # and still following it. An independently assigned child must not move.
    inherited_payees: dict[Key, Payee] = Field(default_factory=dict, max_length=32)


class PayeeOrigin(Origin):
    initial_payee: Payee | None


class Snapshot(Record):
    version: Literal["actual_pair_v1", "actual_pair_v2"]
    complete: bool
    rows: list[Purchase | PayeePurchase] = Field(min_length=1, max_length=2)
    origins: list[Origin | PayeeOrigin] | None = Field(default=None, max_length=2)

    @model_validator(mode="after")
    def check_version(self) -> Self:
        if self.version == "actual_pair_v1" and (
            any(isinstance(r, PayeePurchase) for r in self.rows)
            or any(isinstance(o, PayeeOrigin) for o in self.origins or [])
        ):
            raise ValueError("Local payee evidence requires actual_pair_v2")
        return self


def parse(payload: bytes) -> Snapshot:
    if len(payload) > 262144:
        raise ValueError("snapshot too large")
    return Snapshot.model_validate(json.loads(payload.decode(), object_pairs_hook=_unique_object))


def _allowed(
    rows: Sequence[Purchase], survivor: Purchase, note: str | None, payee: Payee | None
) -> bool:
    gate, context = SafetyFilter(), SafetyContext()
    patches: list[ProposedFix] = []

    def patch(i: int, column: str, old: str, new: str) -> None:
        patches.append(
            ProposedFix(
                fix=CellFix(
                    row=i,
                    column=column,
                    old_value=old,
                    new_value=new,
                    detector_id="duplicate_import",
                ),
                reason="Two native imports of one posted purchase.",
                provenance="deterministic",
                confidence=1.0,
            )
        )

    for i, r in enumerate(rows):
        if r != survivor:
            patch(i, "tombstone", "0", "1")
            continue
        if note != r.notes:
            patch(i, "notes", r.notes or "", note or "")
        if payee is not None:
            if not isinstance(r, PayeePurchase) or r.local_payee is None:
                return False
            if payee != r.local_payee:
                patch(i, "payee", r.local_payee.id, payee.id)
            for j, child in enumerate(r.splits, start=len(rows)):
                previous = r.inherited_payees[child.id]
                if previous != payee:
                    patch(j, "payee", previous.id, payee.id)
    return (
        all(gate.evaluate(p, None, context).verdict == SafetyVerdict.ALLOW for p in patches)
        and gate.evaluate_batch(patches, context).verdict == SafetyVerdict.ALLOW
    )


def _forced(
    rows: Sequence[Purchase],
    origins: Sequence[Origin],
    survivor: Purchase,
    note: str | None,
    payee: Payee | None,
) -> bool:
    """Separate bounded constraint check. Equivalent flat row IDs are interchangeable."""
    ctx = z3.Context()
    solver = z3.Solver(ctx=ctx)
    solver.set(timeout=150)
    keep = [z3.Bool(f"keep{i}", ctx=ctx) for i in range(2)]
    memo = z3.Int("memo", ctx=ctx)
    vocabulary = [None, *(o.initial_notes for o in origins), *(r.notes for r in rows)]
    merchants = [r.local_payee for r in rows if isinstance(r, PayeePurchase)]
    merchant = z3.Int("merchant", ctx=ctx)
    chosen = False
    solver.add(z3.Sum([z3.If(k, 1, 0) for k in keep]) == 1)
    solver.add(
        z3.Sum([z3.If(k, r.amount, 0) for k, r in zip(keep, rows, strict=True)])
        == origins[0].source.amount
    )
    untouched = True
    for k, r in zip(keep, rows, strict=True):
        origin = next(o for o in origins if o.row == r.id)
        if r.splits or r.category:
            solver.add(k)
        if origin.initial_notes != r.notes:
            solver.add(memo == vocabulary.index(r.notes))
            untouched = False
        if isinstance(r, PayeePurchase) and isinstance(origin, PayeeOrigin):
            if r.payee_choice is not None:
                if r.payee_choice != r.local_payee:
                    return False
                solver.add(merchant == merchants.index(r.payee_choice))
                chosen = True
            elif r.local_payee != origin.initial_payee:
                return False
    if untouched:
        solver.add(memo == vocabulary.index(origins[0].initial_notes))
    alternatives = [memo != vocabulary.index(note)]
    if payee is not None:
        if payee not in merchants:
            return False
        if not chosen:
            # Two unedited clients may use distinct IDs for one name. Keep the
            # chosen parent's own assignment and never rewrite the directory.
            if not isinstance(survivor, PayeePurchase):
                return False
            solver.add(merchant == merchants.index(survivor.local_payee))
        alternatives.append(merchant != merchants.index(payee))
    solver.push()
    solver.add(keep[rows.index(survivor)], memo == vocabulary.index(note))
    if payee is not None:
        solver.add(merchant == merchants.index(payee))
    if solver.check() != z3.sat:
        return False
    solver.pop()
    # Hold if a different memo, payee or classification could also be justified.
    solver.add(
        z3.Or(
            *alternatives,
            *[
                k
                for k, r in zip(keep, rows, strict=True)
                if (r.category, r.splits) != (survivor.category, survivor.splits)
            ],
        )
    )
    return solver.check() == z3.unsat


def decide(snapshot: Snapshot) -> dict[str, Any]:
    rows = sorted(snapshot.rows, key=lambda r: r.id)
    origins = snapshot.origins
    check_payee = snapshot.version == "actual_pair_v2"
    receipt = hashlib.sha256(snapshot.model_dump_json().encode()).hexdigest()

    def answer(
        reason: str,
        decision: str = "hold",
        *,
        proposal: dict[str, Any] | None = None,
        witnesses: list[dict[str, Any]] | None = None,
        missing: str | None = None,
    ) -> dict[str, Any]:
        return {
            "version": "actual_decision_v2" if check_payee else "actual_decision_v1",
            "decision": decision,
            "reason": reason,
            "track": "historical" if origins is None else "instrumented",
            "snapshot_sha256": receipt,
            "rows": [r.id for r in rows],
            "proposal": proposal,
            "witnesses": witnesses or [],
            "missing": missing,
            "verify": [
                "same checkpoint",
                "one charge",
                "same split, note and unrelated records",
                *(
                    ["payee on the parent, inherited split lines and account screen"]
                    if check_payee
                    else []
                ),
                "new client and next import",
                "conditional rollback",
            ]
            if proposal
            else [],
        }

    ids = [r.id for r in rows] + [c.id for r in rows for c in r.splits]
    if not snapshot.complete or len(set(ids)) != len(ids):
        return answer(
            "incomplete_or_reused_identity", missing="Complete, disjoint transaction trees"
        )
    for r in rows:
        s = r.source
        try:
            valid_date = date.fromisoformat(s.date).isoformat() == s.date
        except ValueError:
            valid_date = False
        if not valid_date or not s.posted or s.amount != r.amount or not r.bank_data or r.protected:
            return answer("unsupported_or_changed_purchase")
        if r.splits and (
            r.category or len(r.splits) < 2 or sum(c.amount for c in r.splits) != r.amount
        ):
            return answer("invalid_split")
    if len(rows) == 1:
        return answer("single_purchase", "keep")
    a, b = rows
    if a.source.account != b.source.account or a.source.provider_id != b.source.provider_id:
        return answer("different_purchase_keys", "keep")
    if a.source != b.source:
        return answer("source_disagreement")
    if origins is None or len(origins) != 2 or {o.row for o in origins} != {a.id, b.id}:
        return answer(
            "unknown_origin",
            missing="An independent import record for each parent",
            witnesses=[
                {"history": "parallel downloads", "purchases": 1},
                {"history": "intentional copy carrying the bank fields", "purchases": 2},
            ],
        )
    if (
        any(o.source != a.source or o.initial_category is not None for o in origins)
        or origins[0].initial_notes != origins[1].initial_notes
    ):
        return answer("origin_mismatch")
    initial = origins[0].initial_notes
    edits = [r for r in rows if r.notes != initial]
    if len(edits) == 2 and a.notes != b.notes:
        return answer(
            "conflicting_notes",
            missing="Which note should survive?",
            witnesses=[{"row": r.id, "notes": r.notes} for r in rows],
        )
    if any(r.notes is None for r in edits):
        return answer(
            "cleared_memo_may_return", missing="Evidence the next import respects this deletion"
        )
    classified = [r for r in rows if r.splits or r.category]
    if len(classified) > 1:
        return answer(
            "multiple_classifications",
            missing="Select the authoritative classification",
            witnesses=[
                {"row": r.id, "category": r.category, "splits": [c.model_dump() for c in r.splits]}
                for r in rows
            ],
        )
    note = edits[0].notes if edits else initial
    keep = (classified or edits or rows)[0]
    drop = b if keep == a else a
    payee = None
    if check_payee:
        starts = {
            o.row: o.initial_payee
            for o in origins
            if isinstance(o, PayeeOrigin) and o.initial_payee is not None
        }
        current = {
            r.id: r.local_payee
            for r in rows
            if isinstance(r, PayeePurchase) and r.local_payee is not None
        }
        if len(starts) != 2 or len(current) != 2:
            return answer("missing_payee_evidence", missing="Original and current local payees")
        if starts[a.id].name != starts[b.id].name:
            return answer("initial_payee_mismatch", missing="Resolve different starting payees")
        changes = {key: p for key, p in current.items() if p != starts[key]}
        if any(
            p.name == starts[key].name or any(p.id == start.id for start in starts.values())
            for key, p in changes.items()
        ):
            return answer(
                "ambiguous_payee_change", missing="Resolve a possible alias or directory rename"
            )
        choices = {
            r.id: r.payee_choice
            for r in rows
            if isinstance(r, PayeePurchase) and r.payee_choice is not None
        }
        if not changes.keys() <= choices.keys() or any(
            current[key] != choice for key, choice in choices.items()
        ):
            return answer(
                "unconfirmed_payee_choice",
                missing="A matching editor selection for the changed transaction",
            )
        if len(choices) == 2 and choices[a.id] != choices[b.id]:
            return answer(
                "conflicting_payees",
                missing="Which local payee should survive?",
                witnesses=[{"row": key, "payee": p.model_dump()} for key, p in choices.items()],
            )
        payee = next(iter(choices.values()), current[keep.id])
        for row in rows:
            if not isinstance(row, PayeePurchase) or (
                set(row.inherited_payees) != {c.id for c in row.splits}
                or any(value != starts[row.id] for value in row.inherited_payees.values())
            ):
                return answer(
                    "unverified_split_payees",
                    missing="Confirm the original inherited payee on every split line",
                )
    try:
        if not _forced(rows, origins, keep, note, payee):
            return answer("unproven_projection")
    except z3.Z3Exception:
        return answer("solver_inconclusive")
    if not _allowed(rows, keep, note, payee):
        return answer("safety_gate")
    return answer(
        "two_imports_compatible_edits",
        "repair",
        proposal={
            "keep": keep.id,
            "drop": drop.id,
            "notes": note,
            "category": keep.category,
            "splits": [c.model_dump() for c in keep.splits],
            "amount": keep.amount,
            **(
                {
                    "payee": payee.model_dump(),
                    "split_payees": {c.id: payee.id for c in keep.splits},
                }
                if payee is not None
                else {}
            ),
        },
    )
