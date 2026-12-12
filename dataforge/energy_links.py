"""Read-only annual EPA unit to EIA generator link proposals.

Each explicit EPA slot can have several plausible EIA witnesses. Search for a
second *set* of generators, not a second permutation of the same generators.
A unique explanation under these rules is conditional, never physical proof.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import product
from math import isclose, prod

Key = tuple[int, str]
Links = frozenset[Key]


@dataclass(frozen=True)
class Generator:
    key: Key
    mw: float | None
    boilers: frozenset[str] = frozenset()
    status: str = ""
    retirement_year: int | None = None


@dataclass(frozen=True)
class Observation:
    plant: int
    unit: str
    year: int
    candidates: tuple[Generator, ...]
    listed: tuple[tuple[str, float | None], ...] = ()
    existing: Links = frozenset()
    native: Links = frozenset()
    history: tuple[tuple[int, Links], ...] = ()
    peak: float | None = None
    malformed: bool = False
    adjacent: tuple[tuple[int, Links], ...] = ()
    peers: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Decision:
    action: str
    additions: Links
    reason: str
    alternatives: tuple[Links, ...] = ()


def canonical(value: str) -> str:
    """Formatting differences do not establish a match by themselves."""
    return re.sub(r"\d+", lambda m: m[0].lstrip("0") or "0", re.sub("[^A-Z0-9]", "", value.upper()))


def compatible(mw: float | None, other: float | None) -> bool:
    return bool(
        mw and other and mw > 0 and other > 0 and isclose(mw, other, rel_tol=0.04, abs_tol=0.5)
    )


def cohort(o: Observation) -> Links:
    """Recover an ID convention only if it explains the entire plant-year.

    Do not impose one-to-one matching on an incomplete inventory, or sort
    ambiguous names into a pairing. Every number must survive a round trip.
    """
    names = {g.key[1] for g in o.candidates if g.key[0] == o.plant}
    if o.unit not in o.peers or len(names) != len(o.peers) or len(names) < 2:
        return frozenset()
    if names == o.peers:
        return frozenset({(o.plant, o.unit)})

    def sequence(values: frozenset[str] | set[str]) -> dict[str, str]:
        result: dict[str, str] = {}
        forms = set()
        for name in values:
            parsed = re.fullmatch(r"([A-Z]*)([0-9]+)([A-Z]*)", canonical(name))
            if not parsed or parsed[2] in result:
                return {}
            forms.add((parsed[1], parsed[3]))
            result[parsed[2]] = name
        return result if len(forms) == 1 else {}

    source = sequence(o.peers)
    dest = sequence(names)
    if not source or source.keys() != dest.keys():
        return frozenset()
    number = next(n for n, label in source.items() if label == o.unit)
    return frozenset({(o.plant, dest[number])})


def witnesses(label: str, mw: float | None, generators: tuple[Generator, ...]) -> Links:
    exact = frozenset(g.key for g in generators if g.key[1] == label)
    if exact:
        return exact
    key = canonical(label)
    aliases = frozenset(g.key for g in generators if key and canonical(g.key[1]) == key)
    if aliases:
        return aliases
    return frozenset(
        g.key
        for g in generators
        if compatible(mw, g.mw) and g.status not in {"retired", "proposed"}
    )


def explanations(o: Observation, *, limit: int = 4096) -> tuple[Links, ...] | None:
    """Zero, one, or two witnesses. None means we cannot certify the search."""
    slots = [sorted(witnesses(label, mw, o.candidates)) for label, mw in o.listed]
    if not slots or not all(slots):
        return ()
    if prod(map(len, slots)) > limit:
        return None
    found: list[Links] = []
    for assignment in product(*slots):
        keys = frozenset(assignment)
        if len(keys) == len(slots) and keys not in found:
            found.append(keys)
            if len(found) == 2:
                break
    return tuple(found)


def propose(o: Observation) -> Decision:
    """Propose increments only. Ambiguity, malformed inputs and budget exhaustion hold."""

    def hold(reason: str, alternatives: tuple[Links, ...] = ()) -> Decision:
        return Decision("hold", frozenset(), reason, alternatives)

    if o.malformed or len({label for label, _ in o.listed}) != len(o.listed):
        return hold("invalid-facility-list")
    if (
        not o.unit.strip()
        or any(not label.strip() for label, _ in o.listed)
        or any(not g.key[1].strip() for g in o.candidates)
        or len({g.key for g in o.candidates}) != len(o.candidates)
    ):
        return hold("invalid-identifiers")
    possible = explanations(o)
    if possible is None:
        return hold("search-limit")
    if len(possible) > 1:
        return hold("alternative-generator-sets", possible)
    choices = {g.key: g for g in o.candidates}
    local = [g for g in o.candidates if g.key[0] == o.plant]
    same = frozenset(g.key for g in local if g.key[1] == o.unit)
    boiler = frozenset(g.key for g in local if o.unit in g.boilers)
    history = {s for _, s in o.history if s and s <= choices.keys()}
    historical = next(iter(history)) if len(history) == 1 else frozenset()
    neighbors = {s for _, s in o.adjacent if s and s <= choices.keys()}
    adjacent = next(iter(neighbors)) if len(neighbors) == 1 else frozenset()
    if o.existing and (not possible or possible[0] <= o.existing):
        return Decision("keep", frozenset(), "already-linked")
    if possible:
        target = possible[0]
        if o.existing and not o.existing <= target:
            return hold("inconsistent-current", (target, o.existing))
        if historical and not historical <= target:
            return hold("inconsistent-history", (target, historical))
        # A steam turbine shared by multiple boilers need not be a direct
        # association. Boiler evidence can cover a superset of the slots.
        if boiler and not target <= boiler and not boiler <= target:
            return hold("inconsistent-boiler", (target, boiler))
        if len(target) > 1 and boiler and boiler < target:
            return hold("shared-generator", (target, boiler))
        direct = all((o.plant, label) in target for label, _ in o.listed)
        if not direct and not any(target == s for s in (same, boiler, historical, o.native)):
            return hold("unconfirmed-alias", possible)
        reason = "facility-identifiers" if direct else "corroborated-alias"
    else:
        if len(o.listed) > 1:
            return hold("incomplete-facility-set")
        pattern = cohort(o)
        votes = {s for s in (same, boiler, historical, o.native, adjacent, pattern) if s}
        if len(votes) != 1:
            return hold("no-consensus", tuple(sorted(votes, key=sorted)))
        target = next(iter(votes))
        if not target <= choices.keys() or (
            not historical and not boiler and not same and not adjacent and not pattern
        ):
            return hold("no-witness")
        if not (boiler or historical or adjacent or o.peak or pattern) and len(local) > 1:
            return hold("unsupported-unit-identifier", (target,))
        reason = (
            "stable-history"
            if historical
            else "boiler"
            if boiler
            else "neighbor"
            if adjacent
            else "plant-convention"
            if pattern
            else "unit-identifier"
        )
    # A retired generator can still have produced power during the year.
    # Treat retirement in the observation year as plausible only with a
    # complete station shutdown or corroborating evidence across years.
    if any(choices[k].status == "proposed" for k in target - o.existing):
        return hold("proposed-generator", (target,))
    retired = [choices[k] for k in target - o.existing if choices[k].status == "retired"]
    if any(
        choices[k].retirement_year is not None and choices[k].retirement_year < o.year
        for k in target - o.existing
    ):
        return hold("retired-before-observation", (target,))
    if retired and target != boiler and (possible or target != cohort(o)):
        shutdown = all(g.status == "retired" for g in local) and bool(local)
        during = all(g.retirement_year == o.year for g in retired)
        if not during or not (shutdown or target in (adjacent, historical)):
            return hold("status-conflict", (target,))
        if any(g.status == "existing" for g in local) and target != adjacent:
            return hold("possible-replacement", (target,))
        reason = "last-operating-year"
    return Decision("repair", target - o.existing, reason, (target,))
