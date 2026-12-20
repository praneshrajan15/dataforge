"""Ask only for missing members of applicable registers on the authorized offline medium."""

from __future__ import annotations

from itertools import combinations
from pathlib import Path

from dataforge.evidence.authority import Record, digest, read, wire
from dataforge.transactions.strict_json import decode


def choose(decisions: list[Record], budget: int) -> tuple[list[str], str]:
    """Maximize complete sets of requested pages, then minimize reads.

    No reply is guaranteed to arrive. This objective values shared coverage,
    never assumes which way an unknown decision will go.
    """
    needs = [set(row["needs"]) for row in decisions if row["needs"]]
    if not needs:
        return [], "no missing addressable pages"
    if not budget:
        return [], "request budget exhausted"
    universe = sorted(set().union(*needs))
    if len(universe) > 12:
        return [], "request search limit exceeded"
    best: tuple[str, ...] = ()
    count = 0
    for size in range(1, min(budget, len(universe)) + 1):
        for group in combinations(universe, size):
            score = sum(need.issubset(group) for need in needs)
            if score > count:
                best, count = group, score
    return list(best), "requested" if best else "insufficient request budget"


def fetch(sources: Path, bundle: bytes, names: list[str]) -> tuple[bytes, dict[str, str]]:
    """Pin reply bytes. Admission must still verify each signature, scope and edition."""
    packet = decode(bundle)
    attempted = {}
    for name in names:
        try:
            raw = read(sources.with_suffix(".replies") / f"{name}.json")
            answer = decode(raw)
            if (
                not isinstance(answer, dict)
                or set(answer) != {"body", "signature"}
                or not isinstance(answer["body"], dict)
                or digest(wire(answer["body"])) != name
            ):
                raise ValueError("Different material.")
        except (ValueError, OSError, RecursionError):
            attempted[name] = "unavailable or mismatched reply"
            continue
        attempted[name] = digest(raw)
        packet["materials"].append(answer)
    return wire(packet), attempted
