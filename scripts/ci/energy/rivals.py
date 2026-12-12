"""Deterministic comparators. No training labels or target-specific exceptions."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from scipy.optimize import linear_sum_assignment

from dataforge.energy_links import cohort, explanations


def rules(o):
    pool = {g.key for g in o.candidates}
    explicit = {(o.plant, label) for label, _ in o.listed}
    if explicit and explicit <= pool:
        return explicit - o.existing
    if o.existing:
        return set()
    return (
        ({(o.plant, o.unit)} & pool)
        or o.native
        or {g.key for g in o.candidates if o.unit in g.boilers and g.key[0] == o.plant}
    )


def agreement(o):
    if o.existing or o.malformed:
        return set()
    explicit = {(o.plant, label) for label, _ in o.listed}
    return explicit if explicit == o.native else set()


def affinity(a, b):
    if a == b:
        return 10

    def norm(s):
        return re.sub(r"\d+", lambda m: str(int(m[0])), re.sub("[^A-Z0-9]", "", s.upper()))

    x, y = norm(a), norm(b)
    if x and x == y:
        return 8
    if re.findall("[0-9]+", x) and re.findall("[0-9]+", x) == re.findall("[0-9]+", y):
        return 4
    return 2 * SequenceMatcher(None, x, y).ratio()


def score(o, g, label, mw):
    near = max((6 / (1 + abs(y - o.year) / 3) for y, keys in o.history if g.key in keys), default=0)
    points = affinity(label, g.key[1])
    if any(g.key in keys for _, keys in o.adjacent):
        points += 3
    if mw and g.mw:
        delta = abs(g.mw - mw) / mw
        points += 5 if delta < 0.03 else 2 if delta < 0.15 else -2
    if g.key in o.native:
        points += 5
    if o.unit in g.boilers:
        points += 5
    if g.status in {"retired", "proposed"}:
        points -= 2
    return points + near


def optimize(o):
    """Maximize joint compatibility of the listed slots, allowing abstention."""
    if not o.candidates:
        return set()
    if o.listed:
        matrix = [
            [score(o, g, label, mw) for g in o.candidates] + [7.0] * len(o.listed)
            for label, mw in o.listed
        ]
        rows, cols = linear_sum_assignment(matrix, maximize=True)
        if all(c < len(o.candidates) and matrix[r][c] > 7 for r, c in zip(rows, cols, strict=True)):
            return {o.candidates[c].key for c in cols} - o.existing
    if o.existing:
        return set()
    boiler = {g.key for g in o.candidates if o.unit in g.boilers and g.key[0] == o.plant}
    if o.native or boiler:
        return o.native or boiler
    best = max(o.candidates, key=lambda g: score(o, g, o.unit, o.peak))
    return {best.key} if score(o, best, o.unit, o.peak) >= 8 else set()


def shared(o):
    """Choose the highest supporting set on the exact same search frontier."""
    sets = explanations(o)
    if not sets:
        return (o.native - o.existing) or rules(o)

    def support(keys):
        return sum(len(keys & past) / (1 + abs(o.year - y)) for y, past in o.history) + len(
            keys & o.native
        )

    return max(sets, key=support) - o.existing


def calibrated(o):
    """Apply development error controls to the ordinary rule baseline."""
    if o.existing or o.malformed:
        return set()
    expired = {
        g.key for g in o.candidates if g.retirement_year is not None and g.retirement_year < o.year
    }
    active = {
        g.key
        for g in o.candidates
        if g.status not in {"proposed", "retired"} or g.retirement_year == o.year
    }
    boiler = {g.key for g in o.candidates if o.unit in g.boilers}
    candidate = rules(o)
    if not candidate:
        candidate = next(
            (
                s
                for _, s in sorted(o.adjacent, key=lambda pair: abs(pair[0] - o.year))
                if s <= active
            ),
            set(),
        )
    pattern = cohort(o)
    if (
        pattern
        and not pattern & expired
        and not o.listed
        and not boiler
        and (not candidate or candidate == pattern)
    ):
        return pattern
    if (
        not candidate <= active - expired
        or (boiler and boiler < candidate)
        or not (o.listed or o.peak or boiler or o.history or o.adjacent)
    ):
        return set()
    return candidate


METHODS = {
    "native": lambda o: o.native - o.existing,
    "rules": rules,
    "agreement": agreement,
    "assignment": optimize,
    "shared": shared,
    "calibrated": calibrated,
}
