"""Independent bounded check over all admitted component amounts and join identities."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Literal

import z3 as z  # type: ignore[import-untyped]

from .catalog import require
from .language import Program

Amounts = dict[str, int]
Witness = tuple[list[Any], int]


def expected(row: list[Any], policy: str, scale: int, pending: bool = False) -> int:
    parts, reserve, credit, used, override = row
    whole, remainder = divmod(sum(parts), scale)
    result: int = (
        whole
        + int(2 * remainder >= scale)
        + override
        + (credit if bool(used) == pending else 0)
        - (reserve if policy == "gross" else 0)
    )
    return result


@lru_cache(maxsize=256)
def counterexample(
    program: Program, policy: str, scale: int, pending: bool = False
) -> Witness | Literal[False] | None:
    require(policy in ("net", "gross") and scale in (1, 100), "known proof domain")
    require(
        program.divisor in (1, 100)
        and program.source in ("base", "reserve")
        and program.adjust in ("open", "all", "closed", "none")
        and program.deduction in (0, 1)
        and program.manual in (0, 1)
        and program.reduce in ("sum", "first")
        and program.rounding in ("nearest", "truncate"),
        "closed expression language",
    )
    # Symbolic pair of rows. A missing join component admits a spurious match
    # regardless of whether today's account numbers happen to be unique.
    bits = {key: z.Bool(key) for key in ("id", "period", "event")}
    join = z.Solver()
    join.set(timeout=1500)
    join.add(z.Xor(z.And(*[bits[k] for k in program.join]), z.And(*bits.values())))
    if join.check() != z.unsat:
        return False
    a, b, reserve, credit, flag, manual = fields = z.Ints("a b r c f m")
    proof = z.Solver()
    proof.set(timeout=2500)
    proof.add(*[z.And(v >= 0, v <= 99999) for v in fields], flag <= 1)
    # A single component is represented by a zero second summand.
    ref = (2 * (a + b) + scale) / (2 * scale) + z.If(flag == int(pending), credit, 0) + manual
    if policy == "gross":
        ref -= reserve
    raw = a if program.reduce == "first" else a + b
    if program.source == "reserve":
        raw = reserve
    bump = program.divisor // 2 if program.rounding == "nearest" else 0
    extra = {
        "open": z.If(flag == 1, 0, credit),
        "none": 0,
        "closed": z.If(flag == 1, credit, 0),
        "all": credit,
    }[program.adjust]
    candidate = (
        (raw + bump) / program.divisor
        - reserve * program.deduction
        + extra
        + program.manual * manual
    )
    proof.add(candidate != ref)
    verdict = proof.check()
    require(verdict != z.unknown, "complete symbolic proof")
    if verdict == z.unsat:
        # Reject even observationally equivalent mismatched metadata.
        return None if program.rounding == "nearest" and program.divisor == scale else False
    x, y, *rest = [proof.model().eval(v).as_long() for v in fields]
    row = [[x, y], *rest]
    return row, expected(row, policy, scale, pending)


def prove(
    program: Program, rows: dict[str, list[Any]], policy: str, scale: int, pending: bool = False
) -> Amounts:
    require(counterexample(program, policy, scale, pending) is None, "valid universal expression")
    result = {key: expected(row, policy, scale, pending) for key, row in rows.items()}
    require(
        all(0 <= v == program.evaluate(rows[k]) for k, v in result.items()),
        "nonnegative result and correct evaluator",
    )
    return result
