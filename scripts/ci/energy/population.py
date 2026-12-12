"""Construct a blinded additive-link study from public annual records."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict

from .audit import Families

# Examples encountered in public discussions during design never enter the exam.
EXPOSED = frozenset(
    {
        60345,
        55524,
        55098,
        55248,
        2847,
        6061,
        57865,
        58835,
        422,
        58478,
        1571,
        61890,
        60589,
        65285,
        55306,
        59338,
        55481,
        58557,
        54995,
        55080,
        58378,
        61082,
        62115,
        62116,
        64020,
        65978,
        55088,
        58194,
        10382,
        56032,
        6008,
        10,
        330,
        57901,
        1391,
        63628,
    }
)


def groups(mapping, generation, exclude):
    graph = Families()
    plants = {a for a, *_ in mapping} | {a for a, *_ in exclude}
    for a, _, b, *_ in mapping:
        graph.connect([("plant", a), ("plant", b)])
        plants.add(b)
    # Include every generator at these plants, not only the correct candidates.
    for (p, _), years in generation.items():
        if p not in plants:
            continue
        graph.connect(
            [("plant", p), *(("operator", op) for op in set(years.values()) if op is not None)]
        )
    return {p: graph.find(("plant", p)) for p in sorted(plants | EXPOSED)}


def population(mapping, generation, active, recorded, exclude, raw_keys):
    family = groups(mapping, generation, exclude)
    blocked = {family[p] for p in EXPOSED}
    answers = defaultdict(set)
    for a, u, b, g, start, end in mapping:
        for y in active[a, u]:
            if start <= y <= end and y in generation[b, g]:
                answers[a, u, y].add((b, g))
    present = defaultdict(set)
    for p, u, b, g, y in recorded:
        if b and g:
            present[p, u, y].add((b, g))
    units = defaultdict(set)
    for p, u, g in raw_keys:
        units[p, u].add(g)
    forbidden = defaultdict(set)
    for p, u, g in exclude:
        forbidden[p, u].add(g)
    # An excluded generator cannot establish a unit-level negative if the
    # unit has other generators. Require complete coverage of the source key set.
    negatives = {k for k, v in forbidden.items() if units[k] and units[k] == v}
    examples = {}
    for (p, u, y), labels in sorted(answers.items()):
        if family[p] in blocked or (p, u) in negatives:
            continue
        missing = labels - present[p, u, y]
        case = "add" if missing else "preserve"
        examples[p, u, case] = (y, frozenset(missing))
    for p, u in sorted(negatives):
        if (
            family[p] in blocked
            or 2024 not in active[p, u]
            or answers[p, u, 2024]
            or present[p, u, 2024]
        ):
            continue
        examples[p, u, "excluded"] = (2024, frozenset())
    return examples, family


def summarize(examples, family):
    types = Counter()
    families = defaultdict(set)
    for (p, _, label), (_, targets) in examples.items():
        for bucket in (label, "all"):
            types[bucket] += 1
            families[bucket].add(family[p])
        if len(targets) > 1:
            types["multi"] += 1
            families["multi"].add(family[p])
    return {k: {"units": v, "families": len(families[k])} for k, v in sorted(types.items())}


def partition(examples, family):
    plants = defaultdict(list)
    for p, group in family.items():
        plants[group].append(p)

    def rank(group):
        members = ",".join(map(str, sorted(plants[group])))
        return hashlib.sha256(("energy-v1:" + members).encode()).digest()

    order = sorted({family[p] for p, _, _ in examples}, key=rank)
    dev = set(order[::5])
    splits = {"dev": {}, "test": {}}
    for key, value in examples.items():
        splits["dev" if family[key[0]] in dev else "test"][key] = value
    return splits


def qualifies(counts):
    return (
        all(
            counts[s].get(k, {}).get("families", 0) > 0
            for s in ("dev", "test")
            for k in ("multi", "add", "preserve", "excluded")
        )
        and counts["test"]["add"]["families"] >= 100
    )
