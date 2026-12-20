"""A second derivation for positive claims. Walk prerequisites back from the cited rule."""

from __future__ import annotations

from decimal import Decimal, localcontext

from dataforge.evidence.authority import Record, require
from dataforge.evidence.documents import Fact, Index


def check_claim(
    facts: Index, row: dict[str, str], result: Record, effects: list[str], amended: bool
) -> None:
    """Reject a missing alternative or premise even if the proposal digest is consistent.

    This checker shares signature verification and the grammar with the forward
    evaluator. It does not share its join, choice or arithmetic implementation.
    """
    column, day = result["column"], result["day"]
    citations = result["citations"]
    active = [f for f in facts.facts if f.start <= day < f.end]
    known = {name: value for name, value in row.items() if name != column}
    stack: set[str] = set()

    def cited(fact: Fact) -> None:
        require([fact.origin, fact.line] in citations, "Missing prerequisite in claim.")

    def single(options: list[Fact]) -> Fact:
        require(len(options) == 1, "No unique premise for claim.")
        cited(options[0])
        return options[0]

    def matches(fact: Fact) -> bool:
        # Resolve easy disqualifiers before requesting any derived keys.
        if any(known.get(k) and known[k] != v for k, v in fact.where.items()):
            return False
        for key in fact.where:
            if key in known:
                continue
            require(key not in stack and len(stack) < 32, "Cycle or excessive depth.")
            stack.add(key)
            producers = [f for f in active if f.role == "history" and key in f.data]
            compatible = [p for p in producers if matches(p)]
            stack.remove(key)
            if compatible:
                known[key] = single(compatible).data[key]
        if any(known.get(k) and known[k] != v for k, v in fact.where.items()):
            return False
        require(all(known.get(k) for k in fact.where), "Incomplete join.")
        return True

    rule = single([f for f in active if f.role == "notices" and matches(f)]).data
    channels = rule["channels"].split()
    require(
        result["channels"] == channels and not facts.gaps.keys() & set(channels),
        "Incomplete exception evidence.",
    )
    require(rule["mode"] != "unsupported", "Unsupported policy.")
    overrides = [f for f in active if f.role == "decisions" and f.name in channels and matches(f)]
    if overrides:
        answer = single(overrides).data[column]
    elif rule["mode"] in {"optional", "blank"}:
        require(rule["mode"] == "blank" or not row[column], "No authority for removal.")
        answer = ""
    elif rule["mode"] == "lookup":
        assignments = [
            f
            for f in active
            if f.role == "history" and f.name == rule["basis"] and column in f.data and matches(f)
        ]
        answer = single(assignments).data[column]
    else:
        readings = [
            f for f in active if f.role == "readings" and f.name == rule["basis"] and matches(f)
        ]
        sample = single(readings).data
        require(sample["unit"] == rule["unit"], "Unexpected unit.")
        controls = [
            f
            for f in active
            if f.role == "calibrations"
            and all(sample[k] == f.data[k] for k in ("instrument", "lot", "unit"))
            and matches(f)
        ]
        scale = single(controls).data
        with localcontext() as ctx:
            ctx.prec = 96
            require(
                Decimal(scale["tolerance"]) >= Decimal(scale["uncertainty"]),
                "Insufficient precision.",
            )
            factor, rate = Decimal(scale["factor"]), Decimal(sample["rate"])
            require(factor > 0 and rate > 0, "Rate or factor missing.")
            computed = Decimal(sample["raw"]) * rate * factor
            answer = f"{computed:.{int(scale['places'])}f}"
            require(Decimal(answer) == computed, "Rounding would lose information.")
    old = row[column]
    require(result["old"] == old and answer == result["new"], "Unsupported value.")
    require(result["action"] == ("preserve" if old == answer else "repair"), "Wrong action.")
    if answer != old:
        permission = "amend" if amended else "fill" if not old else "replace"
        require(permission in effects and (answer or "clear" in effects), "Unauthorized change.")
