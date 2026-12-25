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
    width = 0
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
            require(isinstance(pair, list) and len(pair) in (2, 5), "Invalid route outcomes.")
            width = width or len(pair)
            require(len(pair) == width, "Mixed comparison formats.")
            if width == 5:
                require(
                    tick(pair[2]) <= tick(pair[0])
                    and tick(pair[4]) <= tick(pair[3]) <= tick(pair[1]),
                    "Invalid repair counts.",
                )
            require(0 <= tick(pair[0]) <= tick(pair[1]) <= 512 and pair[1] > 0, "Invalid counts.")
        difference = sample[b][0] / sample[b][1] - sample[a][0] / sample[a][1]
        if width == 5:
            # Require agreement in direction on total rows and distinct
            # corrections at both readings, as well as per exposed row.
            deltas = [sample[b][j] - sample[a][j] for j in (0, 2, 3, 4)]
            if not all(d * difference > 0 for d in deltas):
                difference = 0.0
            else:
                scale = max(sample[a][1], sample[b][1])
                difference = min([difference, *(d / scale for d in deltas)], key=abs)
        deficits[a][int(i >= split)].append(difference)
        deficits[b][int(i >= split)].append(-difference)
    rules = []
    for role, (train, check) in deficits.items():
        if len(train) >= 2 and check and sum(check) > 0:
            if width == 5 and (sum(d > 0 for d in train) < 2 or sum(check) < max(check) / 2):
                continue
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
    if len(soft) >= 2 and len(set(soft)) == 1:
        # Repeated consistent outcomes favor a persistent service regime.
        chance = (0.5 + 4 * sum(soft)) / (1 + 4 * len(soft))
    values = []
    repairs = []
    for signal in signals:
        role = _role(signal)
        units = imported.get(role, 8)
        # A completed local chain measures its own success rate. Give each
        # export at most one vote, irrespective of its number of copies.
        mass = 0.5
        total = units * mass
        # An empty optional field can be verified without any election.
        # A blank needing a lookup or measurement changes on a valid answer.
        conditional = 4.0
        if not signal["existing"] and not signal["conditional"]:
            if signal["optional"] or signal["blank"]:
                conditional = 2.0
            elif signal["measured"] or signal["lookup"]:
                conditional = 8.0
        support = 1.0
        for age, episode in enumerate(reversed(episodes[-16:])):
            matches = [
                g
                for g in episode
                if _role(g["signals"]) == role
                and all(
                    g["signals"][k] == signal[k]
                    for k in (
                        "primary",
                        "joint",
                        "linked",
                        "existing",
                        "optional",
                        "multiple",
                        "blank",
                        "register",
                        "measured",
                    )
                )
            ]
            if matches:
                weight = 0.5 ** (age / 4)
                total += (
                    weight * 8 * sum(g["verified"] / g["total"] for g in matches) / len(matches)
                )
                mass += weight
                known = [g for g in matches if g["verified"] and "repairs" in g]
                if known:
                    conditional += (
                        weight * 8 * sum(g["repairs"] / g["verified"] for g in known) / len(known)
                    )
                    support += weight
        repairs.append(round(conditional / support))
        values.append(max(1, round(total / mass)))
    return {
        "rules": rules,
        "delivery": chance,
        "units": values,
        "repairs": repairs,
        "episodes": len(episodes),
    }
