"""Enumerate syntax only. The checker supplies separating inputs on demand."""

from __future__ import annotations

from collections.abc import Callable
from itertools import product
from typing import Any, Literal

from .language import Program

Witness = tuple[list[Any], int]


def propose(checker: Callable[[Program], Witness | Literal[False] | None]) -> tuple[Program, int]:
    failures: list[Witness] = []
    for count, fields in enumerate(
        product(
            ("reserve", "base"),
            (("id",), ("id", "period", "event")),
            ("first", "sum"),
            (1, 100),
            (0, 1),
            ("none", "all", "closed", "open"),
            (0, 1),
            ("truncate", "nearest"),
        ),
        1,
    ):
        candidate = Program(*fields)
        if any(candidate.evaluate(row) != required for row, required in failures):
            continue
        error = checker(candidate)
        if error is None:
            return candidate, count
        if error:
            failures.append(error)
    raise ValueError("no admissible expression")
