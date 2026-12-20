"""Resolve an objective from all authorized evidence, including adverse alternatives."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from dataforge.evidence.authority import Record
from dataforge.evidence.documents import Fact, Index


class HoldError(Exception):
    """A row has an unresolved premise."""


def _scaled(reading: Fact, calibration: Fact) -> str:
    data, scale = reading.data, calibration.data
    if Fraction(scale["uncertainty"]) > Fraction(scale["tolerance"]):
        raise HoldError("uncertainty exceeds the permitted tolerance")
    factor, rate = Fraction(scale["factor"]), Fraction(data["rate"])
    if factor <= 0 or rate <= 0:
        raise HoldError("need positive scale and rate")
    places = int(scale["places"])
    numerator = Fraction(data["raw"]) * factor * rate * (10**places)
    if numerator.denominator != 1:
        raise HoldError("no exact answer at the stated precision")
    digits = str(int(numerator)).zfill(places + 1)
    return digits if not places else digits[:-places] + "." + digits[-places:]


def _join(links: list[Fact], values: dict[str, str], used: list[Fact]) -> dict[str, str]:
    """Derive a key only after excluding all competing producers for that key."""
    pending: dict[str, list[Fact]] = {}
    blocked = {}
    for fact in links:
        pending.setdefault(next(iter(fact.data)), []).append(fact)
    for _ in range(16):
        found = {}
        for name, candidates in pending.items():
            possible = [
                f
                for f in candidates
                if not any(values.get(k) and values[k] != v for k, v in f.where.items())
            ]
            if any(not values.get(k) for f in possible for k in f.where):
                continue
            used.extend(possible)
            if len(possible) == 1:
                found[name] = possible[0].data[name]
            else:
                blocked[name] = "overlapping history" if possible else "history gap"
        for name in found.keys() | blocked.keys():
            pending.pop(name, None)
        if not found:
            break
        values.update(found)
    for name, unresolved in pending.items():
        used.extend(unresolved)
        blocked[name] = "missing relationship, cycle or join depth limit"
    return blocked


def decide(index: Index, row: dict[str, str], day: int, column: str) -> Record:
    """Return one proposed value or a hold with citations to the live alternatives."""
    relevant = [f for f in index.facts if f.start <= day < f.end]
    values = {k: v for k, v in row.items() if k != column}
    used: list[Fact] = []
    channels: list[str] = []
    questions: dict[str, str] = {}
    needed: set[str] = set()
    links = [f for f in relevant if f.role == "history" and column not in f.data]
    blocked = _join(links, values, used)

    def select(role: str, candidates: list[Fact]) -> list[Fact]:
        possible = []
        missing: set[str] = set()
        for f in candidates:
            if f.role != role or any(values.get(k) and values[k] != v for k, v in f.where.items()):
                continue
            used.append(f)
            possible.append(f)
            missing.update(k for k in f.where if not values.get(k))
        if missing:
            gaps = [f"{k} ({blocked.get(k, 'unknown')})" for k in sorted(missing)]
            raise HoldError(f"need {role} key " + ", ".join(gaps))
        return possible

    def single(role: str, candidates: list[Fact]) -> Fact:
        possible = select(role, candidates)
        if len(possible) != 1:
            raise HoldError(("conflicting " if possible else "missing ") + role)
        return possible[0]

    def resolve() -> tuple[str, str]:
        rule = single("notices", relevant).data
        if rule["mode"] == "unsupported":
            raise HoldError("unsupported material clause")
        channels.extend(rule["channels"].split())
        exceptions = select("decisions", [f for f in relevant if f.name in channels])
        questions.update({c: index.gaps[c] for c in channels if c in index.gaps})
        if len(exceptions) > 1:
            raise HoldError("conflicting case decisions")
        if questions:
            if questions.keys() <= index.absent.keys():
                for channel in questions:
                    needed.update(index.absent[channel])
            raise HoldError(", ".join(f"{c} {gap}" for c, gap in questions.items()))
        if exceptions:
            return exceptions[0].data[column], "case decision"
        if rule["mode"] == "optional" and row[column]:
            raise HoldError("optional entry needs an explicit decision before removal")
        if rule["mode"] in {"blank", "optional"}:
            return "", rule["mode"] + " with no election"
        sources = [f for f in relevant if f.name == rule["basis"]]
        if rule["mode"] == "lookup":
            entry = single("history", [f for f in sources if column in f.data])
            return entry.data[column], "dated assignment"
        reading = single("readings", sources)
        if reading.data["unit"] != rule["unit"]:
            raise HoldError("unit differs from notice")
        calibration = single(
            "calibrations",
            [
                f
                for f in relevant
                if f.role == "calibrations"
                and all(f.data[k] == reading.data[k] for k in ("unit", "instrument", "lot"))
            ],
        )
        return _scaled(reading, calibration), "calibrated reading"

    old = row[column]
    try:
        new, reason = resolve()
        action = "preserve" if new == old else "repair"
    except HoldError as stop:
        action, new, reason = "hold", old, str(stop)
    return {
        "action": action,
        "new": new,
        "old": old,
        "reason": reason,
        "citations": [[f.origin, f.line] for f in used],
        "channels": channels,
        "questions": questions,
        "needs": sorted(needed),
    }


def inquiries(decisions: list[dict[str, Any]]) -> list[Record]:
    """Group common requests. Count exposed cases without promising favorable replies."""
    groups: dict[str, list[str]] = {}
    for decision in decisions:
        for name, why in decision["questions"].items():
            groups.setdefault(name + " " + why, []).append(decision["key"])
    return [
        {"ask": name, "affected": keys, "guaranteed": 0}
        for name, keys in sorted(groups.items(), key=lambda x: (-len(x[1]), x[0]))
    ]
