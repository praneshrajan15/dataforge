"""Discover review hypotheses on the original table. Never construct an executable fix."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations

from dataforge.detectors.base import Issue
from dataforge.detectors.missing_value import is_missing
from dataforge.table import TableLike, column_names, column_values, row_count

# Bound complete search by the number of row/key evaluations. Never truncate
# the family and then report agreement among the keys we happened to try.
_MAX_VISITS = 2_000_000
_Row = tuple[str, ...]
_Key = tuple[int, ...]


@dataclass(frozen=True)
class BlankEvidence:
    """An observational explanation, including a concrete reason for abstention."""

    value: str | None
    reason: str


def _absent(value: str) -> bool:
    return is_missing(value) or value in {"<NA>", "NaT"}


def _project(row: _Row, key: _Key) -> _Row:
    return tuple(row[i] for i in key)


def _groups(donors: set[_Row], target: int, key: _Key) -> dict[_Row, tuple[str, int]] | None:
    """None means a counterexample. An empty mapping means inadequate support."""
    groups: dict[_Row, tuple[str, int]] = {}
    for row in donors:
        group = _project(row, key)
        if any(_absent(v) for v in group):
            return {}
        value, count = groups.get(group, (row[target], 0))
        if value != row[target]:
            return None
        groups[group] = (value, count + 1)
    # Require variation that survives deletion of any single donor. A unique
    # identifier, one repeated record and a constant outcome all fail this test.
    if len({value for value, n in groups.values() if n >= 2}) < 2:
        return {}
    return groups


def _conditional(donors: set[_Row], target: int, key: _Key) -> dict[_Row, tuple[str, int]]:
    """Try each part of a contradicted pair as a context.

    Within that entire slice, the other component must predict at least
    two repeated outcomes with no counterexample. Never select only the
    majority inside a contested group.
    """
    stable: dict[_Row, tuple[str, int]] = {}
    for context, predictor in (key, key[::-1]):
        slices: dict[str, set[_Row]] = defaultdict(set)
        for row in donors:
            if _absent(row[context]) or _absent(row[predictor]):
                return {}
            slices[row[context]].add(row)
        for label, records in slices.items():
            found = _groups(records, target, (predictor,))
            if not found:
                continue
            for (value,), match in found.items():
                group = (label, value) if context == key[0] else (value, label)
                stable[group] = match
    return stable


def _investigate(
    names: list[str], rows: list[_Row], target: int, blanks: list[int]
) -> dict[int, BlankEvidence]:
    masked = set(blanks)
    donors = {row for i, row in enumerate(rows) if i not in masked and not _absent(row[target])}
    answers: dict[int, set[str]] = defaultdict(set)
    support: dict[int, list[str]] = defaultdict(list)
    unknown: dict[int, str] = {}
    contradicted: list[int] = []
    others = [i for i in range(len(names)) if i != target]
    # A pair adds information only if each single-column explanation
    # actually has counterexamples on the same set of observed records.
    for size in (1, 2):
        for key in combinations(others if size == 1 else contradicted, size):
            groups = _groups(donors, target, key)
            if groups is None and size == 1:
                contradicted.append(key[0])
            conditional = groups is None and size == 2
            if conditional:
                groups = _conditional(donors, target, key)
            if not groups:
                continue
            label = repr(tuple(names[i] for i in key))
            if conditional:
                label += " within a consistent subset"
            for index in blanks:
                group = _project(rows[index], key)
                match = groups.get(group)
                if conditional and match is None:
                    continue
                if match is None or match[1] < 2:
                    unknown[index] = f"Insufficient distinct witnesses for {label}."
                else:
                    answers[index].add(match[0])
                    support[index].append(f"{label} ({match[1]} distinct records)")

    result: dict[int, BlankEvidence] = {}
    for index in blanks:
        evidence = ", ".join(support[index])
        if len(answers[index]) > 1:
            result[index] = BlankEvidence(None, f"Observed groupings disagree across {evidence}.")
        elif index in unknown:
            result[index] = BlankEvidence(None, unknown[index])
        elif answers[index]:
            result[index] = BlankEvidence(
                next(iter(answers[index])),
                f"Observed agreement on {evidence}. An unseen exception remains possible.",
            )
        else:
            result[index] = BlankEvidence(None, "No consistent grouping with repeated witnesses.")
    return result


def _lost_separator(value: str) -> str | None:
    whole, _, fraction = value.partition(".")
    if fraction.isascii() and fraction.isdigit() and whole.removeprefix("-").isdigit():
        return whole + fraction
    return None


def discover_peer_evidence(
    df: TableLike, issues: list[Issue]
) -> dict[tuple[int, str], BlankEvidence]:
    """Evaluate all eligible one- and two-column explanations before suggesting a value."""
    targets: dict[str, list[int]] = defaultdict(list)
    anomalies: dict[str, list[int]] = defaultdict(list)
    for issue in issues:
        if issue.issue_type == "missing_value" and issue.actual == "":
            targets[issue.column].append(issue.row)
        elif issue.issue_type in {
            "outlier",
            "entity_consensus",
            "decimal_shift",
            "format_violation",
        }:
            anomalies[issue.column].append(issue.row)
    if not targets and not anomalies:
        return {}
    names = list(column_names(df))
    width = len(names)
    # Pair search plus two possible context partitions and their group checks.
    visits = row_count(df) * (len(targets) + len(anomalies)) * width * max(1, width - 1)
    if 5 * visits // 2 > _MAX_VISITS:
        return {
            (index, name): BlankEvidence(None, "Complete grouping search exceeds work limit.")
            for name, blanks in targets.items()
            for index in blanks
        }
    columns = [map(str, column_values(df, name)) for name in names]
    rows = list(zip(*columns, strict=True))
    results: dict[tuple[int, str], BlankEvidence] = {}
    for name, blanks in targets.items():
        for index, finding in _investigate(names, rows, names.index(name), blanks).items():
            results[index, name] = finding
    # A second, independent masking pass for flagged nonblank anomalies.
    # Keep original spelling (including precision), require a unique textual
    # inverse, and never let these masks improve evidence for a blank.
    for name, flagged in anomalies.items():
        target = names.index(name)
        counts = Counter(row[target] for row in rows)
        inverses: dict[str, set[str]] = defaultdict(set)
        for value, count in counts.items():
            digits = _lost_separator(value)
            if digits is not None and count > 1:
                inverses[digits].add(value)
        possible = [
            i for i in flagged if counts[rows[i][target]] == 1 and rows[i][target] in inverses
        ]
        if not possible:
            continue
        for index, finding in _investigate(names, rows, target, possible).items():
            if finding.value is not None and inverses[rows[index][target]] == {finding.value}:
                results[index, name] = BlankEvidence(
                    finding.value, f"Possible lost decimal point. {finding.reason}"
                )
    return results
