"""Grant-specific template migration and incomplete history decisions."""

from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import openpyxl
from rules import Block
from surfaces import book_read, book_structure, csv_read, csv_stage, digest, recalc


@dataclass(frozen=True)
class Template:
    identity: str
    migration: bool
    fields: tuple[str, ...]


def migrate(old: Path, current: Path, permit: Template, folder: Path) -> Path:
    """Transfer permitted inputs only into an exact, trusted template."""
    if digest(current) != permit.identity or not permit.migration:
        raise Block("template or migration permission")
    source = book_structure(old, "Retired")
    target = book_structure(current)
    if (len(source) != len(target) or [r.key for r in source] != [r.key for r in target]
            or permit.fields != ("p", "q", "b", "a", "included")):
        raise Block("input mapping")
    if any(r.point.b not in range(4) or r.point.a != 5 for r in source):
        raise Block("invalid input")
    # Keep the publisher's formula and the independent analyst annotation.
    expected = tuple(replace(new, point=prior.point, note=prior.note)
                     for new, prior in zip(target, source, strict=True))
    out = folder / (uuid4().hex + ".xlsx")
    workbook = openpyxl.load_workbook(current)
    sheet = workbook.active
    for i, row in enumerate(expected, 2):
        for j, v in enumerate(vars(row.point).values(), 3):
            sheet.cell(i, j, v)
        sheet.cell(i, 9, row.note)
    workbook.save(out)
    workbook.close()
    recalc(out)
    if book_read(out).rows != expected:
        raise Block("migration changed a protected cell")
    return out


def months(groups: frozenset[str] | None = None) -> set[int]:
    """Enumerate every two-of-four prior pair, with a fixed unaffected singleton."""
    from itertools import combinations

    allowed = {frozenset(g) for g in combinations("abcd", 2)}
    if groups is not None:
        if groups not in allowed:
            raise Block("inconsistent history")
        allowed = {groups}
    return {1 + len(pair ^ {"a", "b"}) for pair in allowed}


def resume(prior: Path, version: str, known: dict, folder: Path, authorized: bool,
           earlier: frozenset[str] | None = None, was_five: bool | None = None) -> tuple:
    """The rounded aggregate and a six-row reader have different proof obligations."""
    saved = csv_read(prior)
    june = ("count", "2026-06-01")
    if (not authorized or version != saved.version or len(known) != 5 or
            set(saved.values) != set(known) | {june} or june in known):
        raise Block("release prerequisites")
    choices = {n for n in months(earlier) if was_five is None or (n == 5) == was_five}
    if not choices:
        raise Block("contradictory evidence")
    results = {round(Fraction(sum(known.values()) + n, 6)) for n in choices}
    average = next(iter(results)) if len(results) == 1 else None
    if len(choices) > 1:
        need = "June equals five?" if average is None else "exact June"
        return average, prior, need
    desired = {**saved.values, **known, june: next(iter(choices))}
    return average, csv_stage(prior, folder, saved, desired), None
