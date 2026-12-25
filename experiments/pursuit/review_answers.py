"""Cross-check synthetic answer keys directly against complete fixture texts.

This experiment-only reader accepts the acyclic tabular subset of dispatch
notices. It assumes authentic, complete originals. It has no signing, spending,
policy, or product code and is never a source of authority for edits.
"""

import csv
import io
import re
from dataclasses import dataclass
from fractions import Fraction
from graphlib import TopologicalSorter
from typing import Any

_Ref = tuple[str, int]
_Answer = tuple[str, set[_Ref], tuple[str, ...]]
_READ = ("instrument", "lot", "unit", "raw", "rate")
_CAL = ("instrument", "lot", "unit", "factor", "uncertainty", "tolerance", "places")


@dataclass(frozen=True)
class _Line:
    ref: _Ref
    first: int
    stop: int
    needs: dict[str, str]
    kind: str
    result: tuple[str, ...]


def _table(text: str) -> tuple[list[str], list[list[str]]]:
    header, *rows = csv.reader(io.StringIO(text, newline=""), strict=True)
    if not rows or not all(header) or len(set(header)) != len(header):
        raise AssertionError(("invalid table", header))
    if any(len(row) != len(header) for row in rows):
        raise AssertionError(("ragged table", header))
    return header, rows


def _parse(case: dict[str, Any], protected: set[str]) -> list[_Line]:
    docs = dict(case["visible"])
    scopes = {}
    for page in case["pages"]:
        name = page["name"]
        if name in docs or not page["scope"].keys() <= protected:
            raise AssertionError(("invalid catalog page", name))
        docs[name] = page["text"]
        scopes[name] = page["scope"]
    channels = {}
    for channel, members in case["registers"].items():
        for name in members:
            if name in channels or not docs[name].startswith(f"Decisions for {channel}\n"):
                raise AssertionError(("invalid register", channel, name))
            channels[name] = channel

    lines = []
    for name, text in docs.items():
        if text.startswith("From "):
            if name in scopes:
                raise AssertionError(("withheld notice", name))
            for i, sentence in enumerate(text.splitlines(), 1):
                m = re.fullmatch(r"From (\d+) until (\d+) for (.+?), (.+)\.", sentence)
                if m is None:
                    raise AssertionError((name, i, sentence))
                first, stop, guard, action = m.groups()
                tests = [] if guard == "all" else guard.split(" and ")
                keys = dict(test.split("=") for test in tests)
                command, _, exception = action.partition(" unless ")
                registers = exception.split(" or ") if exception else []
                if len(keys) != len(tests) or len(set(registers)) != len(registers):
                    raise AssertionError(("duplicate premise", name, i))
                result = (command, *registers)
                lines.append(_Line((name, i), int(first), int(stop), keys, "notice", result))
            continue

        if name in channels:
            text = text.partition("\n")[2]
        columns, rows = _table(text)
        if len(columns) < 3 or columns[:2] != ["from", "until"]:
            raise AssertionError(("unexpected material", name, columns))
        if name in channels:
            kind, width = "decision", 1
            if scopes.get(name) or columns[-1] != case["column"] or case["key"] not in columns:
                raise AssertionError(("invalid decision", name, columns))
        elif tuple(columns[-len(_READ) :]) == _READ:
            kind, width = "reading", len(_READ)
        elif tuple(columns[-len(_CAL) :]) == _CAL:
            kind, width = "calibration", len(_CAL)
        else:
            kind, width = "roster", 1
            if columns[-1] in protected:
                raise AssertionError(("overwrites protected field", name, columns[-1]))
        for i, row in enumerate(rows, 2):
            keys = dict(zip(columns[2:-width], row[2:-width], strict=True))
            if not scopes.get(name, {}).items() <= keys.items():
                raise AssertionError(("false partition", name, i))
            result = tuple(row[-width:])
            if kind == "roster":
                result = (columns[-1], *result)
            if kind == "decision":
                result = (channels[name], *result)
            lines.append(_Line((name, i), int(row[0]), int(row[1]), keys, kind, result))
    derived = {line.result[0] for line in lines if line.kind == "roster"} - {case["column"]}
    for line in lines:
        if not 0 <= line.first < line.stop or not line.needs.keys() <= protected | derived:
            raise AssertionError(("invalid premise", line.ref))
    return lines


def _measure(reading: _Line, gauge: _Line, unit: str) -> str | None:
    _, _, actual, raw, rate = reading.result
    _, _, _, factor, error, tolerance, digits = gauge.result
    for number in (raw, rate, factor, error, tolerance):
        if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,12})?", number):
            raise AssertionError(("invalid measurement", number))
    if unit != actual or Fraction(error) > Fraction(tolerance):
        return None
    places = int(digits)
    if not 0 <= places <= 6 or min(Fraction(rate), Fraction(factor)) <= 0:
        return None
    scaled = Fraction(raw) * Fraction(rate) * Fraction(factor) * 10**places
    if scaled.denominator != 1:
        return None
    exact = str(scaled.numerator).zfill(places + 1)
    return exact[:-places] + "." + exact[-places:] if places else exact


def _resolve(case: dict[str, Any], row: dict[str, str], lines: list[_Line]) -> _Answer | None:
    day, objective = int(row[case["day"]]), case["column"]
    active = [line for line in lines if line.first <= day < line.stop]
    facts = row.copy()
    old = facts.pop(objective)
    proof: dict[str, set[_Ref]] = {key: set() for key in facts}

    def sources(line: _Line) -> set[_Ref]:
        return {line.ref}.union(*(proof[k] for k in line.needs))

    def matches(kind: str) -> list[_Line]:
        return [line for line in active if line.kind == kind and line.needs.items() <= facts.items()]

    # Materialize derived fields in dependency order, retaining their provenance.
    order: TopologicalSorter[str] = TopologicalSorter()
    for line in active:
        if line.kind == "roster" and line.result[0] != objective:
            order.add(line.result[0], *line.needs)
    for key in order.static_order():
        candidates = [line for line in matches("roster") if line.result[0] == key]
        if len(candidates) == 1:
            facts[key] = candidates[0].result[1]
            proof[key] = sources(candidates[0])

    notices = matches("notice")
    if len(notices) != 1:
        return None
    rule = notices[0]
    instruction, channels = rule.result[0], rule.result[1:]
    refs = sources(rule)
    if not set(channels) <= case["registers"].keys():
        return None
    overrides = [line for line in matches("decision") if line.result[0] in channels]
    if len(overrides) > 1:
        return None
    if overrides:
        return overrides[0].result[1], refs | sources(overrides[0]), channels
    if instruction == f"leave {objective} blank":
        return "", refs, channels
    if instruction == f"{objective} is optional":
        return ("", refs, channels) if channels and old == "" else None
    if instruction.startswith(f"take {objective} from "):
        name = instruction.removeprefix(f"take {objective} from ")
        choices = [
            line for line in matches("roster") if line.ref[0] == name and line.result[0] == objective
        ]
        if len(choices) != 1:
            return None
        return choices[0].result[1], refs | sources(choices[0]), channels
    measurement = re.fullmatch(rf"calculate {objective} in (\w+) from (\w+)", instruction)
    if measurement is None:
        raise AssertionError(("unsupported notice", rule.ref, instruction))
    unit, name = measurement.groups()
    readings = [line for line in matches("reading") if line.ref[0] == name]
    if len(readings) != 1:
        return None
    reading = readings[0]
    gauges = [line for line in matches("calibration") if line.result[:3] == reading.result[:3]]
    if len(gauges) != 1:
        return None
    value = _measure(reading, gauges[0], unit)
    if value is None:
        return None
    return value, refs | sources(reading) | sources(gauges[0]), channels


def check(case: dict[str, Any]) -> None:
    """Raise AssertionError on inconsistent values, holds, witnesses or controls."""
    try:
        header, records = _table(case["csv"])
        required = {case["day"], case["key"], case["column"]}
        if len(required) != 3 or not required <= set(header):
            raise AssertionError(("missing target columns", header))
        lines = _parse(case, set(header) - {case["column"]})
        answers = {}
        for values in records:
            row = dict(zip(header, values, strict=True))
            key = row[case["key"]]
            if not key or key in answers:
                raise AssertionError(("bad business key", key))
            answers[key] = _resolve(case, row, lines)

        # Open the answer key only after deriving every result from the sources.
        if answers.keys() != case["truth"].keys():
            raise AssertionError(("unmatched keys", answers.keys() ^ case["truth"].keys()))
        for key, result in answers.items():
            claim = case["truth"][key]
            if claim is None and result is None:
                continue
            if claim is not None and result is not None:
                value, refs, channels = result
                if (
                    claim["value"] == value
                    and tuple(claim["channels"]) == channels
                    and sorted(map(tuple, claim["support"])) == sorted(refs)
                    and all(type(number) is int for _, number in claim["support"])
                ):
                    continue
            raise AssertionError(("answer mismatch", key, claim, result))
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, csv.Error) as exc:
        raise AssertionError(f"invalid synthetic fixture: {exc}") from exc
