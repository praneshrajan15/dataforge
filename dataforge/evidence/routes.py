"""Order purchases by projected terminal yield across alternative evidence paths."""

from typing import Any

from dataforge.evidence import chains
from dataforge.evidence.authority import Record, fields, require, tick

ROLES = ("conditional", "election", "lookup", "measured")


def validate(rules: Any) -> list[Record]:
    """Accept bounded discounts only, with no identifiers or executable fields."""
    if not isinstance(rules, list) or len(rules) > len(ROLES):
        raise ValueError("Invalid route profile.")
    seen = set()
    for rule in rules:
        fields(rule, "role units")
        role = rule["role"]
        require(role in ROLES and role not in seen, "Unknown or repeated role.")
        require(1 <= tick(rule["units"]) <= 7, "Invalid terminal yield.")
        seen.add(role)
    return rules


def fit(samples: list[Record | None]) -> list[Record]:
    """Shrink a persistent within-pair yield deficit toward equal productivity."""
    require(isinstance(samples, list) and len(samples) <= 512, "Expected up to 512 comparisons.")
    split = len(samples) * 2 // 3
    deficits: dict[str, tuple[list[float], list[float]]] = {k: ([], []) for k in ROLES}
    for i, sample in enumerate(samples):
        if sample is None:
            continue
        require(
            isinstance(sample, dict) and len(sample) == 2 and set(sample) <= set(ROLES),
            "Need two alternative routes.",
        )
        a, b = sorted(sample)
        for pair in sample.values():
            require(isinstance(pair, list) and len(pair) == 2, "Expected verified and total.")
            require(0 <= tick(pair[0]) <= tick(pair[1]) <= 512 and pair[1] > 0, "Invalid counts.")
        difference = sample[b][0] / sample[b][1] - sample[a][0] / sample[a][1]
        deficits[a][int(i >= split)].append(difference)
        deficits[b][int(i >= split)].append(-difference)
    rules = []
    for role, (train, check) in deficits.items():
        if len(train) >= 2 and check and sum(check) > 0:
            discount = round(8 * sum(train) / (1 + len(train)))
            if discount > 0:
                rules.append({"role": role, "units": max(1, 8 - discount)})
    return validate(rules)


def _role(signal: chains.Signals) -> str:
    if signal["conditional"]:
        return "conditional"
    if signal["optional"] and signal["existing"]:
        return "election"
    if signal["measured"]:
        return "measured"
    return "lookup" if signal["lookup"] else "other"


def forecast(
    signals: list[chains.Signals],
    lessons: list[Record],
    episodes: list[list[Record]],
    rules: list[Record],
) -> Record:
    """Use only active receipts. Never fill absent counterfactuals from local outcomes."""
    imported = {r["role"]: r["units"] for r in validate(rules)}
    soft = [e["success"] for e in lessons[-96:] if not e["firm"]][-16:]
    chance = (0.5 + sum(soft)) / (1 + len(soft))
    values = []
    for signal in signals:
        role = _role(signal)
        units = imported.get(role, 8)
        # A completed local chain measures its own success rate. Give each
        # export at most one vote, irrespective of its number of copies.
        mass = 1.0
        total = float(units)
        for age, episode in enumerate(reversed(episodes[-16:])):
            matches = [
                g
                for g in episode
                if _role(g["signals"]) == role
                and all(g["signals"][k] == signal[k] for k in ("primary", "joint", "linked"))
            ]
            if matches:
                weight = 0.5 ** (age / 4)
                total += (
                    weight * 8 * sum(g["verified"] / g["total"] for g in matches) / len(matches)
                )
                mass += weight
        values.append(max(1, round(total / mass)))
    return {"rules": rules, "delivery": chance, "units": values, "episodes": len(episodes)}
