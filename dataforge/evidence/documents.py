"""Interpret written notices and dated CSV originals in the dispatch exchange dialect."""

from __future__ import annotations

import re
from dataclasses import dataclass

from dataforge.evidence.authority import DAY, NAME, Capture, Record, matches, require
from dataforge.transactions.conservation import records

TOKEN = r"[A-Za-z0-9_.-]{1,80}"
NUMBER = r"[0-9]{1,12}(?:\.[0-9]{1,12})?"
READING = ["instrument", "lot", "unit", "raw", "rate"]
CALIBRATION = ["instrument", "lot", "unit", "factor", "uncertainty", "tolerance", "places"]


@dataclass(frozen=True)
class Fact:
    """An effective interval, equality conditions and the original citation."""

    role: str
    name: str
    start: int
    end: int
    where: dict[str, str]
    data: dict[str, str]
    origin: str
    line: int


@dataclass(frozen=True)
class Index:
    """All supported interpretations. A missing or incomplete register stays visible."""

    facts: list[Fact]
    gaps: dict[str, str]
    members: dict[str, list[str]]
    absent: dict[str, set[str]]


def _notice(line: str, column: str, origin: str, position: int) -> Fact:
    sentence = re.fullmatch(rf"From ({DAY}) until ({DAY}) for ([^,]+), (.+)\.", line)
    if not sentence:
        raise ValueError(f"Unsupported notice at {origin} line {position}.")
    start, end, scope, clause = sentence.groups()
    where: dict[str, str] = {}
    if scope != "all":
        for pair in scope.split(" and "):
            match = re.fullmatch(rf"({NAME})=({TOKEN})", pair)
            if not match or match[1] in where:
                raise ValueError(f"Ambiguous condition in {origin}.")
            where[match[1]] = match[2]
    body, separator, exceptions = clause.partition(" unless ")
    channels = exceptions.split(" or ") if separator else []
    require(
        all(matches(c, NAME) for c in channels) and len(set(channels)) == len(channels),
        "Unsupported exception channel.",
    )
    data = {"channels": " ".join(channels)}
    lookup = re.fullmatch(rf"take {column} from ({NAME})", body)
    scale = re.fullmatch(rf"calculate {column} in ({NAME}) from ({NAME})", body)
    if lookup:
        data.update(mode="lookup", basis=lookup[1])
    elif scale:
        data.update(mode="measure", unit=scale[1], basis=scale[2])
    elif body == f"leave {column} blank":
        data.update(mode="blank")
    elif body == f"{column} is optional" and channels:
        data.update(mode="optional")
    else:
        # Preserve scope even when the operative phrase is outside the grammar.
        data.update(mode="unsupported")
    return Fact("notices", column, int(start), int(end), where, data, origin, position)


def _table(doc: Record, origin: str, key: str, column: str) -> tuple[str, str, list[Fact]]:
    text = doc["text"]
    name = doc["name"]
    event = text.startswith("Decisions for ")
    if event:
        line, _, text = text.partition("\n")
        name = line.removeprefix("Decisions for ")
        require(matches(name, NAME), "Unknown decision register.")
    header, *rows = records(text.encode())
    require(
        header[:2] == ["from", "until"]
        and len(header) >= 3
        and all(matches(h, NAME) for h in header),
        "Unsupported history header.",
    )
    if event:
        role, outputs = "decisions", [column]
        require(header[-1] == column and key in header[2:-1], "Expected a case-specific decision.")
    elif header[-len(CALIBRATION) :] == CALIBRATION:
        role, outputs = "calibrations", CALIBRATION
    elif header[-len(READING) :] == READING:
        role, outputs = "readings", READING
    else:
        role, outputs = "history", [header[-1]]
    result = []
    for line_no, row in enumerate(rows, 2):
        require(all(matches(x, DAY) for x in row[:2]), "Invalid effective date.")
        keys = header[2 : -len(outputs)]
        where = dict(zip(keys, row[2 : -len(outputs)], strict=True))
        data = dict(zip(outputs, row[-len(outputs) :], strict=True))
        require(all(matches(x, TOKEN) for x in where.values()), "Empty or invalid source key.")
        for field, value in data.items():
            if role in {"readings", "calibrations"} and field in {
                "factor",
                "uncertainty",
                "tolerance",
                "raw",
                "rate",
            }:
                require(matches(value, NUMBER), "Invalid decimal spelling.")
            elif role == "calibrations" and field == "places":
                require(matches(value, "[0-6]"), "Unsupported precision.")
            else:
                require(matches(value, TOKEN) or (event and value == ""), "Invalid source value.")
        result.append(Fact(role, name, int(row[0]), int(row[1]), where, data, origin, line_no))
    return role, name, result


def index(capture: Capture, column: str, header: list[str], now: int) -> Index:
    """Discover roles from full content and check standing for the inferred role."""
    facts: list[Fact] = []
    seen: dict[str, set[str]] = {}
    for origin, doc in sorted(capture.documents.items()):
        if doc["text"].startswith("From "):
            role = "notices"
            batch = [
                _notice(line, column, origin, pos)
                for pos, line in enumerate(doc["text"].splitlines(), 1)
            ]
        else:
            role, name, batch = _table(doc, origin, capture.key, column)
            if role == "decisions":
                seen.setdefault(name, set()).add(origin)
        require(role in capture.powers[doc["issuer"]], f"No delegation for {role} at {origin}.")
        for fact in batch:
            require(
                fact.start < fact.end and column not in fact.where,
                "Invalid interval or circular use of the objective.",
            )
            if role == "history" and column not in fact.data:
                require(
                    not fact.data.keys() & set(header), "A lookup cannot redefine protected inputs."
                )
        facts.extend(batch)
        require(len(facts) <= 1024, "Source row limit exceeded.")
    gaps: dict[str, str] = {}
    members: dict[str, list[str]] = {}
    absent: dict[str, set[str]] = {}
    requested = {c for f in facts if f.role == "notices" for c in f.data["channels"].split()}
    for name in sorted(requested):
        present = seen.get(name, set())
        if name not in capture.closures:
            gaps[name] = "need exclusive registration guarantee"
            continue
        through, expected = capture.closures[name]
        members[name] = sorted(expected)
        if through < now:
            gaps[name] = f"need closure through {now}"
        elif present - expected:
            gaps[name] = "conflicting register membership"
        elif expected - present:
            absent[name] = expected - present
            gaps[name] = "missing pages " + " ".join(sorted(expected - present))
    return Index(facts, gaps, members, absent)
