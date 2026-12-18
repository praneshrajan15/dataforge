"""Small closed, serializable expression language shared by all renderers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Program:
    source: str
    join: tuple[str, ...]
    reduce: str
    divisor: int
    deduction: int
    adjust: str
    manual: int
    rounding: str

    def evaluate(self, row: list[Any]) -> int:
        parts, reserve, credit, used, override = row
        raw = sum(parts) if self.reduce == "sum" else parts[0]
        if self.source != "base":
            raw = reserve
        offset = self.divisor // 2 if self.rounding == "nearest" else 0
        include = {"open": 1 - used, "all": 1, "none": 0, "closed": used}[self.adjust]
        result: int = (
            (raw + offset) // self.divisor
            - reserve * self.deduction
            + credit * include
            + self.manual * override
        )
        return result

    def formula(self, base: str, reserve: str, credit: str, used: str, manual: str) -> str:
        amount = f"ROUND(({base})/{self.divisor},0)"
        if self.deduction:
            amount += "-" + reserve
        factor = f"(1-{used})" if self.adjust == "open" else used
        return f"{amount}+{credit}*{factor}+{manual}"
