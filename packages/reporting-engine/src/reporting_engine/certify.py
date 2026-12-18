"""Independent recipient. Check coverage by enumerating edge subsets and policy products."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import combinations, product
from typing import Any

from .ports import require, wire


def _validate(data: dict[str, Any]) -> None:
    require(
        set(data) == {"end", "units", "parents", "edges"}
        and type(data["end"]) is int
        and data["end"] >= 1,
        "incomplete inventory",
    )
    units, parents = {}, {}
    for uid, site, start, stop, flag in data["units"]:
        require(
            uid.isalnum()
            and site.isalnum()
            and uid not in units
            and all(type(v) is int for v in (start, stop, flag))
            and stop >= start
            and flag in (0, 1),
            "unit conflict",
        )
        units[uid] = start
    for p, last, state in data["parents"]:
        require(
            p.isalnum()
            and p not in parents
            and type(last) is int
            and state in ("yes", "maybe", "no"),
            "predecessor conflict",
        )
        parents[p] = last
    require(len(units) <= 6 and len(parents) <= 3, "outside proof bound")
    seen = set()
    for p, u in data["edges"]:
        require(
            (p, u) not in seen and p in parents and u in units and parents[p] < units[u],
            "invalid lineage",
        )
        seen.add((p, u))


def _match(data: dict[str, Any], predicates: list[Any]) -> Iterator[list[tuple[str, str]]]:
    _validate(data)
    needed = {p for p, _, state in data["parents"] if state == "yes"}
    allowed = {p for p, _, state in data["parents"] if state != "no"}
    for size in range(len(needed), len(allowed) + 1):
        for subset in combinations(data["edges"], size):
            used = {p for p, _ in subset}
            if (
                not needed <= used <= allowed
                or len(used) != size
                or len({u for _, u in subset}) != size
            ):
                continue
            if all(
                ((p in used if u == "*" else [p, u] in subset) == positive)
                for (p, u), positive in predicates
            ):
                yield sorted(subset)


def _evaluate(data: dict[str, Any], policy: tuple[Any, ...], pairs: list[Any]) -> dict[str, Any]:
    pop, exception, gap, grain = policy
    end = data["end"]
    starts_after = {u: t + gap + 1 for p, u in pairs for q, t, _ in data["parents"] if p == q}
    continuing = {
        u for u, _, a, _, _ in data["units"] if u in starts_after and a <= starts_after[u]
    }
    rows = [
        (u, s)
        for u, s, a, b, f in data["units"]
        if {"active": a <= end and b >= 1, "head": a <= end <= b, "entry": 1 <= a <= end}[pop]
        and (not f or exception == "all" or (exception == "rescue" and u in continuing))
    ]
    fresh = [(u, s) for u, s in rows if u not in continuing]
    index = int(grain == "site")
    total = len({row[index] for row in rows})
    new = len({row[index] for row in fresh})
    values = {
        "episodes": len(rows),
        "starts": new,
        "rate": None if not total else new * 10000 // total,
    }
    for site in {row[1] for row in data["units"]}:
        values["local" + site] = sum(s == site for _, s in rows)
        values["new" + site] = len({r[index] for r in fresh if r[1] == site})
    return values


def _coverage(x: dict[str, Any]) -> dict[str, Any]:
    require(
        set(x)
        == {
            "past",
            "live",
            "policy",
            "glossary",
            "prior",
            "menu",
            "answers",
            "now",
            "budget",
            "decision_due",
            "due",
            "horizon",
        },
        "inventory gap",
    )
    schema: dict[str, list[Any]] = {
        "population": ["entry", "head", "active"],
        "exception": ["omit", "rescue", "all"],
        "gap": [99, 2, 0],
        "grain": ["site", "unit"],
    }
    policies = list(product(*schema.values()))
    for source in (x["policy"], x["glossary"]):
        for name, value in source.items():
            if name not in schema or wire(value) not in map(wire, schema[name]):
                return {"hold": "scope"}
            policies = [r for r in policies if r[list(schema).index(name)] == value]
    for record in x["past"]:
        require(set(record) == {"data", "observed"}, "uncovered history")
        matches = list(_match(record["data"], []))
        surviving = []
        for rule in policies:
            for links in matches:
                results = _evaluate(record["data"], rule, links)
                if all(
                    k in results and wire(results[k]) == wire(v)
                    for k, v in record["observed"].items()
                ):
                    surviving.append(rule)
                    break
        policies = surviving
    offers = {o["id"]: o for o in x["menu"]}
    require(len(offers) == len(x["menu"]), "duplicate offer")
    predicates = []
    for key, answer in x["answers"].items():
        offer = offers[key]
        require(
            offer["purpose"] == "report"
            and (answer in ("yes", "no") or (answer == "unknown" and offer.get("uncertain"))),
            "unsupported answer",
        )
        if answer != "unknown":
            predicates.append((offer["test"], answer == "yes"))
    worlds: list[Any] = []
    claims: dict[str, set[int | None]] = {}
    for links, rule in product(_match(x["live"], predicates), policies):
        worlds.append([*rule, links])
        row = _evaluate(x["live"], rule, links)
        for ident, name, limit, earlier in x["prior"]:
            require(
                ident.isalnum()
                and "prior" + ident not in row
                and not name.startswith("prior")
                and type(limit) is int
                and type(earlier) is bool,
                "invalid prior register",
            )
            v = row[name]
            row["prior" + ident] = None if v is None else int((v < limit) == earlier)
        for key, v in row.items():
            claims.setdefault(key, set()).add(v)
    if not worlds:
        return {"hold": "conflict"}
    return {"worlds": worlds, "claims": {k: list(v) for k, v in claims.items()}}


def normalized(proof: dict[str, Any]) -> bytes:
    """Allow equivalent orderings while preserving multiplicity, nulls and exact types."""
    if set(proof) == {"hold"}:
        return wire(proof)
    require(set(proof) == {"worlds", "claims"}, "unexpected assertion")
    worlds = [[a, b, c, d, sorted(links)] for a, b, c, d, links in proof["worlds"]]
    return wire(
        [sorted(worlds, key=wire), {k: sorted(v, key=wire) for k, v in proof["claims"].items()}]
    )


def certify(snapshot: dict[str, Any], proof: dict[str, Any]) -> None:
    """Reject unsupported claims without providing the missing interpretation to the worker."""
    require(normalized(proof) == normalized(_coverage(snapshot)), "uncertified edition")
