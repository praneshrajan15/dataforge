"""Learn service counting conventions from adjudications, then investigate for readers."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from itertools import product
from typing import Any

_DOMAINS = {
    "population": ("active", "head", "entry"),
    "exception": ("all", "omit", "rescue"),
    "gap": (0, 2, 99),
    "grain": ("unit", "site"),
}


def _assignments(data: dict[str, Any]) -> Iterator[list[tuple[str, str]]]:
    choices = []
    for parent, last, state in data["parents"]:
        options: list[tuple[str, str] | None] = [] if state == "yes" else [None]
        if state != "no":
            options.extend(
                (parent, uid)
                for uid, _, start, _, _ in data["units"]
                if last < start and [parent, uid] in data["edges"]
            )
        choices.append(options)
    for allocation in product(*choices):
        links = [link for link in allocation if link]
        if len({uid for _, uid in links}) == len(links):
            yield sorted(links)


def _counts(rule: tuple[Any, ...], data: dict[str, Any], links: list[Any]) -> dict[str, Any]:
    cohort, exception, gap, grain = rule
    exits = {p: last for p, last, _ in data["parents"]}
    resumed = {u: exits[p] for p, u in links}
    counts: dict[str, Any] = {"episodes": 0}
    starts, denominator = set(), set()
    end = data["end"]
    for uid, site, start, stop, flag in data["units"]:
        counts.setdefault("local" + site, 0)
        counts.setdefault("new" + site, 0)
        if start > end or stop < 1 or (cohort == "head" and stop < end):
            continue
        if cohort == "entry" and start < 1:
            continue
        same = uid in resumed and start - resumed[uid] <= gap + 1
        if flag and (exception == "omit" or (exception == "rescue" and not same)):
            continue
        key = site if grain == "site" else uid
        counts["episodes"] += 1
        counts["local" + site] += 1
        denominator.add(key)
        if not same and key not in starts:
            starts.add(key)
            counts["new" + site] += 1
    counts["starts"] = len(starts)
    counts["rate"] = 10000 * len(starts) // len(denominator) if denominator else None
    return counts


def _possible(x: dict[str, Any]) -> Iterator[tuple[list[Any], dict[str, Any], dict[str, bool]]]:
    rules = list(
        product(
            *(
                [
                    v
                    for v in domain
                    if all(group.get(k, v) == v for group in (x["policy"], x["glossary"]))
                ]
                for k, domain in _DOMAINS.items()
            )
        )
    )
    for example in x["past"]:
        matches = list(_assignments(example["data"]))
        facts = example["observed"].items()
        rules = [
            rule
            for rule in rules
            if any(facts <= _counts(rule, example["data"], links).items() for links in matches)
        ]
    for links in _assignments(x["live"]):
        tests = {
            o["id"]: any(p == o["test"][0] and o["test"][1] in ("*", u) for p, u in links)
            for o in x["menu"]
        }
        if any(v != "unknown" and tests[k] != (v == "yes") for k, v in x["answers"].items()):
            continue
        for rule in rules:
            result = _counts(rule, x["live"], links)
            for ident, key, limit, previous in x["prior"]:
                value = result[key]
                result["prior" + ident] = (
                    None if value is None else int((value >= limit) != previous)
                )
            yield [*rule, links], result, tests


def _claims(worlds: list[Any]) -> dict[str, Any]:
    return {
        key: sorted({r[key] for _, r, _ in worlds}, key=lambda v: (v is not None, v))
        for key in worlds[0][1]
    }


def _strategy(
    x: dict[str, Any], worlds: list[Any], choices: list[Any], at: int, left: int
) -> tuple[Any, ...]:
    settled = [
        k for k, values in _claims(worlds).items() if len(values) == 1 and None not in values
    ]
    urgent = sum(k.startswith("prior") for k in settled)
    score = (
        urgent if at <= x["decision_due"] else 0,
        len(settled) - urgent if at <= x["due"] else 0,
        0,
        0,
    )
    action = None
    for offer in choices:
        cost = offer["cost"]
        arrival = at + offer["delay"]
        if (
            offer["purpose"] != "report"
            or cost > left
            or arrival >= offer["until"]
            or arrival > min(x["horizon"], max(x["due"], x["decision_due"]))
        ):
            continue
        parts: dict[bool, list[Any]] = {False: [], True: []}
        for world in worlds:
            parts[world[2][offer["id"]]].append(world)
        # A non-separating read or a possible non-answer can't improve a guarantee.
        if not all(parts.values()) or offer.get("uncertain"):
            continue
        remaining = [o for o in choices if o != offer]
        a, b, c, d = min(
            _strategy(x, part, remaining, arrival, left - cost)[0] for part in parts.values()
        )
        candidate = a, b, c - cost, d - 1
        if candidate > score:
            score, action = candidate, offer["id"]
    return score, action


def solve(x: dict[str, Any]) -> dict[str, Any]:
    """Propose a permitted distinguishing observation or an edition-specific joint proof."""
    for clause in (x["policy"], x["glossary"]):
        if any(
            k not in _DOMAINS or type(v) is not type(_DOMAINS[k][0]) or v not in _DOMAINS[k]
            for k, v in clause.items()
        ):
            return {"hold": "scope"}
    worlds = list(_possible(x))
    if not worlds:
        return {"hold": "conflict"}
    choices = sorted((o for o in x["menu"] if o["id"] not in x["answers"]), key=lambda o: o["id"])
    _, ask = _strategy(x, worlds, choices, x["now"], x["budget"])
    if ask:
        return {"ask": ask}
    return {"worlds": [world for world, _, _ in worlds], "claims": _claims(worlds)}


def main() -> None:
    """Read one sanitized snapshot from the lab transport. No authority to publish."""
    print(json.dumps(solve(json.load(sys.stdin)), allow_nan=False))


if __name__ == "__main__":
    main()
