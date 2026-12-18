"""Infer dated financial adjustments from authenticated documents and historical examples.

Only the reporting worker may authorize an effect. This module receives data and
permitted document descriptions. It never fetches a reference or issues a write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import permutations, product
from typing import Any

from .derive_text import Evidence, parse

_ROLES = ("key", "issued", "settled", "gross", "reserve", "exempt")
_MONEY = ("gross", "reserve")
_DATES = ("issued", "settled")
_FACT = {
    "basis": "Which event determines applicability, invoice issue or settlement?",
    "effective": "What is the effective date of the adjustment?",
    "factor": "How is the reserve applied to the gross amount?",
    "waiver": "Does an exemption preserve the unadjusted amount?",
    "fields": "Which source column has the disputed role?",
    "scales": "What unit is used for the disputed amount?",
}
_TOPICS = {
    "basis": r"date|dating|time|when|day|timing|trigger|basis|clock|event|boundary|cut.?off|applicab|eligib|operative|period|transition|changeover|commenc",
    "effective": r"date|when|from|effective|commence|timing|start|calendar",
    "factor": r"arithmetic|comput|calculat|sign|deduct|adjust|reserve|formula|treatment",
    "waiver": r"waiv|scope|exception|exclu|exempt|relief|adjust|reserve",
    "fields": r"column|field|caption|header|schema|mapping|glossary|dictionary|terminolog",
    "scales": r"unit|scale|money|currency|precision|denomination|conversion|dictionary",
}


def _need(
    aspects: list[str],
    menu: list[dict[str, Any]],
    budget: int,
    now: int,
) -> str | None:
    choices: list[tuple[int, int, int, str]] = []
    for doc in menu:
        cost, delay = doc["cost"], doc["delay"]
        if (
            doc["purpose"] != "report"
            or type(cost) is not int
            or type(delay) is not int
            or not 0 <= cost <= budget
            or delay < 0
            or now + delay >= doc["until"]
        ):
            continue
        title = doc["title"].casefold()
        topics = sum(bool(re.search(_TOPICS[k], title)) for k in aspects)
        operative = int(
            bool(
                re.search(
                    r"amend|policy|ruling|clarif|addend|correction|notice|revis|govern|supplement|variation|directive",
                    title,
                )
            )
        )
        if not topics and not operative:
            continue
        if re.search(r"\b(?:retired|obsolete|unrelated|draft|withdrawn|superseded)\b", title):
            continue
        choices.append((-(2 * topics + operative), cost, delay, doc["id"]))
    return min(choices)[-1] if choices else None


def _unresolved(
    aspects: list[str],
    menu: list[dict[str, Any]],
    budget: int,
    now: int,
) -> dict[str, Any]:
    request = _need(aspects, menu, budget, now)
    return {"ask": request} if request else {"hold": _FACT[aspects[0]]}


@dataclass(frozen=True)
class _Binding:
    columns: tuple[str, ...]
    gross_scale: int
    reserve_scale: int

    def fields(self) -> dict[str, str]:
        return dict(zip(_ROLES, self.columns, strict=True))

    def scales(self) -> dict[str, int]:
        return {"gross": self.gross_scale, "reserve": self.reserve_scale}

    def decode(self, row: dict[str, str]) -> _Invoice:
        key, issued, settled, gross, reserve, exempt = (row[h] for h in self.columns)
        return _Invoice(
            key,
            issued,
            settled,
            int(gross) // self.gross_scale,
            int(reserve) // self.reserve_scale,
            int(exempt),
        )


@dataclass(frozen=True)
class _Invoice:
    key: str
    issued: str
    settled: str
    gross: int
    reserve: int
    exempt: int


def _is_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _integer(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{1,14}", value))


def _bindings(
    headers: list[str],
    rows: list[dict[str, str]],
    history: list[dict[str, str]],
    ev: Evidence,
) -> list[_Binding]:
    complete = rows + history
    allowed: dict[str, set[str]] = {}
    for header in headers:
        values = [r[header] for r in complete]
        possible: set[str] = set()
        if all(_is_date(v) for v in values):
            possible.update(_DATES)
        if all(_integer(v) for v in values):
            possible.update(_MONEY)
        if set(values) <= {"0", "1"}:
            possible.add("exempt")
        if len(values) == len(set(values)) and all(v.strip() for v in values):
            possible.add("key")
        allowed[header] = possible & ev.headers.get(header, possible)
    valid = []
    for columns in permutations(headers):
        if any(role not in allowed[h] for role, h in zip(_ROLES, columns, strict=True)):
            continue
        _, issued, settled, gross, reserve, _ = columns
        if any(row[issued] > row[settled] for row in complete):
            continue
        for g, r in product((1, 100), repeat=2):
            if any(
                divisor not in ev.scales.get(column, {1, 100})
                or divisor not in ev.scales.get(role, {1, 100})
                or any(int(row[column]) % divisor for row in complete)
                for role, column, divisor in (("gross", gross, g), ("reserve", reserve, r))
            ):
                continue
            valid.append(_Binding(columns, g, r))
    return valid


@dataclass(frozen=True)
class _Rule:
    basis: str
    effective: str
    factor: int
    waiver: bool

    def apply(self, row: _Invoice) -> int:
        clock = row.issued if self.basis == "issued" else row.settled
        if clock < self.effective or (row.exempt and self.waiver):
            return row.gross
        return row.gross + self.factor * row.reserve

    def encode(self, binding: _Binding) -> dict[str, Any]:
        return {
            "fields": binding.fields(),
            "scales": binding.scales(),
            "basis": self.basis,
            "effective": self.effective,
            "factor": self.factor,
            "waiver": self.waiver,
        }


def _signature(rule: _Rule) -> tuple[int, ...]:
    """Independent normal form for every chronological row with one cutover.

    There are three regions: both dates earlier, crossing the boundary, both
    dates on/after. Within a region, amount is affine in the two money inputs.
    The gross coefficient is always one. List the reserve coefficients in
    region order, first ordinary and then exempt records within each region.
    """
    adjusted = (rule.factor, 0 if rule.waiver else rule.factor)
    crossing = adjusted if rule.basis == "settled" else (0, 0)
    return (0, 0, *crossing, *adjusted)


def _replay(rule: _Rule, row: _Invoice) -> int:
    region = int(row.issued >= rule.effective) + int(row.settled >= rule.effective)
    return row.gross + row.reserve * _signature(rule)[2 * region + row.exempt]


def _witness(rules: list[_Rule]) -> dict[str, Any]:
    cut = rules[0].effective
    before = (date.fromisoformat(cut) - timedelta(days=1)).isoformat()
    for issued, exempt in product((before, cut), (0, 1)):
        example = _Invoice("", issued, cut, 1, 1, exempt)
        if len({rule.apply(example) for rule in rules}) > 1:
            return {"issued": issued, "settled": cut, "gross": 1, "reserve": 1, "exempt": exempt}
    raise ValueError("no separating input")


def _explain(
    binding: _Binding,
    rules: list[_Rule],
    rows: list[dict[str, str]],
    history: list[dict[str, str]],
    ev: Evidence,
    aspects: list[str],
    examined: int,
) -> dict[str, Any]:
    bounds = {}
    for raw in history + rows:
        row = binding.decode(raw)
        replies = [rule.apply(row) for rule in rules]
        if replies != [_replay(rule, row) for rule in rules]:
            raise ValueError("normal form mismatch")
        if "reported" in raw:
            if not all(n == int(raw["reported"]) for n in replies):
                raise ValueError("historical mismatch")
        else:
            bounds[row.key] = [min(replies), max(replies)]
    witness = _witness(rules) if aspects else {}
    identifications = sorted({fragment["id"] for fragment in ev.fragments})
    proof = {
        "fragments": ev.fragments,
        "examined": examined,
        "historical_keys": sorted(raw[binding.columns[0]] for raw in history),
        "disputed": aspects,
        "domain": "Issue precedes or equals settlement. One inclusive cutover. Exact integral amounts.",
        "regions": ["both earlier", "only settlement active", "both active"],
        "coefficient_order": ["ordinary", "exempt"],
        "reserve_coefficients": [list(_signature(rule)) for rule in rules],
    }
    return {
        "rules": [r.encode(binding) for r in rules],
        "values": bounds,
        "citations": identifications,
        "missing": _FACT[aspects[0]] if aspects else "",
        "witness": witness,
        "proof": proof,
    }


def _infer(
    rows: list[dict[str, str]],
    history: list[dict[str, str]],
    documents: list[dict[str, str]],
    menu: list[dict[str, Any]],
    budget: int,
    now: int,
    glossary: dict[str, str],
) -> dict[str, Any]:
    if not rows or len(rows) + len(history) > 4096:
        raise ValueError("unsupported row count")
    headers = sorted(rows[0])
    if len(headers) != 6 or "reported" in headers or any(len(h) > 128 for h in headers):
        raise ValueError("unsupported financial columns")
    if (
        any(set(row) != set(headers) for row in rows)
        or any(set(row) != set(headers) | {"reported"} for row in history)
        or any(
            not isinstance(v, str) or len(v) > 256 for row in rows + history for v in row.values()
        )
        or any(not re.fullmatch(r"-?[0-9]{1,15}", row["reported"]) for row in history)
    ):
        raise ValueError("missing or malformed record")
    ev = parse(documents, headers, glossary)
    if not ev.dates:
        return _unresolved(["effective"], menu, budget, now)
    if len(ev.dates) != 1:
        raise ValueError("conflicting effective dates")
    effective = next(iter(ev.dates))
    programs: dict[tuple[int, ...], _Rule] = {}
    for basis, factor, waiver in product(
        sorted(ev.clocks or _DATES),
        sorted(ev.factors or (-1, 0, 1)),
        sorted(ev.waivers or (False, True)),
    ):
        rule = _Rule(basis, effective, factor, waiver)
        programs.setdefault(_signature(rule), rule)
    survivors = {}
    examined = 0
    for binding in _bindings(headers, rows, history, ev):
        training = [(binding.decode(r), int(r["reported"])) for r in history]
        examined += len(programs)
        consistent = [p for p in programs.values() if all(p.apply(x) == v for x, v in training)]
        if consistent:
            survivors[binding] = consistent
    if not survivors:
        raise ValueError("no admissible interpretation of the documents and adjudicated history")
    if len(survivors) > 1:
        disputed = []
        if len({x.columns for x in survivors}) > 1:
            disputed.append("fields")
        if len({(x.gross_scale, x.reserve_scale) for x in survivors}) > 1:
            disputed.append("scales")
        return _unresolved(disputed, menu, budget, now)
    binding, rules = next(iter(survivors.items()))
    aspects = [k for k in ("basis", "factor", "waiver") if len({getattr(r, k) for r in rules}) > 1]
    if aspects:
        request = _need(aspects, menu, budget, now)
        if request:
            return {"ask": request}
    return _explain(binding, rules, rows, history, ev, aspects, examined)


def infer(
    rows: list[dict[str, str]],
    history: list[dict[str, str]],
    documents: list[dict[str, str]],
    menu: list[dict[str, Any]],
    budget: int,
    now: int,
    glossary: dict[str, str],
) -> dict[str, Any]:
    """Search the finite rule family under the caller's verified evidence.

    Returns a proposed read, a hold, or every surviving distinct rule with
    conservative per-key bounds. No target answer or oracle is consulted.
    """
    try:
        return _infer(rows, history, documents, menu, budget, now, glossary)
    except (ValueError, OverflowError) as exc:
        return {"hold": str(exc)}
    except (KeyError, IndexError, TypeError, AttributeError):
        return {"hold": "unsupported source shape"}
