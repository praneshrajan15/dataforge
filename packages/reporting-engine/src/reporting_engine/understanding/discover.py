"""Reason over unbound report exports. Worker code has no database access."""

from __future__ import annotations

import re
from itertools import permutations
from typing import Any

from ..continuity import _assignments, _claims, _strategy
from ..ports import digest
from .evidence import coverage
from .language import address, resolve, separator

_LAYOUTS = (
    ("ticket|serial", "branch|venue", "admitted|began", "ended|through", "flag|review"),
    ("origin|sender", "last|departed", "disposal|outcome"),
    ("opened", "present", "counted"),
)


def _decode(tables: dict[str, Any]) -> tuple[Any, ...]:
    found, bridges, paths = {}, [], {}
    for name, grid in tables.items():
        fields, *rows = grid
        if len(fields) != len(set(fields)) or any(len(r) != len(fields) for r in rows):
            raise ValueError("malformed grid")
        if len(fields) == 2:
            bridges.append((name, rows))
            continue
        for k, layout in enumerate(_LAYOUTS):
            offsets = [
                [i for i, f in enumerate(fields) if re.fullmatch(pattern, f.casefold())]
                for pattern in layout
            ]
            if all(len(col) == 1 for col in offsets) and len(layout) == len(fields):
                if k in found:
                    raise ValueError("competing sources")
                found[k] = [[row[col[0]] for col in offsets] for row in rows]
                paths[str(k)] = [name, [fields[col[0]] for col in offsets]]
                break
        else:
            raise ValueError("unknown fields")
    if len(found) != 3 or len(bridges) > 3:
        raise ValueError("missing register")
    units, parents, cases = (found[i] for i in range(3))
    return units, parents, cases, bridges, paths


def _joins(
    parents: list[Any], units: list[Any], bridges: list[Any]
) -> list[tuple[set[tuple[str, str]], list[Any]]]:
    """Infer all paths by inclusion of key domains, in either direction."""
    valid = {u[0] for u in units}
    start = {p[0] for p in parents}
    paths = []
    for route in permutations(bridges):
        stack: list[tuple[set[tuple[str, str]], list[Any]]] = [({(p, p) for p in start}, [])]
        for name, rows in route:
            next_stack = []
            for links, path in stack:
                for direction in (0, 1):
                    pairs = {(r[direction], r[1 - direction]) for r in rows}
                    if len(pairs) != len(rows) or not {a for a, _ in pairs} <= {
                        b for _, b in links
                    }:
                        continue
                    edges = {(p, u) for p, b in links for a, u in pairs if a == b}
                    if edges or not start:
                        next_stack.append((edges, [*path, [name, direction]]))
            stack = next_stack
        for edges, path in stack:
            if {u for _, u in edges} <= valid:
                paths.append((edges, path))
    return paths


def _row(rule: dict[str, Any], mask: str, data: dict[str, Any], links: list[Any]) -> dict[str, Any]:
    last = {p: t for p, t, _ in data["parents"]}
    predecessor = {u: last[p] for p, u in links}
    sites: dict[str, set[str]] = {s: set() for _, s, *_ in data["units"]}
    included = set()
    row = {}
    for uid, site, start, end, flag in data["units"]:
        gap = start - predecessor[uid] - 1 if uid in predecessor else 32
        index = address(1 <= start <= data["end"], start <= data["end"] <= end, not flag, gap)
        qualifies = (int(mask, 16) >> index) & 1
        row["member" + uid] = qualifies
        if qualifies:
            key = uid if rule["grain"] == "units" else site
            included.add(key)
            sites[site].add(key)
    row.update({"site" + site: len(ids) for site, ids in sites.items()})
    row["total"] = len(included)
    return row


def solve(x: dict[str, Any], memory: dict[str, Any]) -> dict[str, Any]:
    """Return a request, a precise hold or a checkable proof for one obligation."""
    result = _solve(x, memory)
    if not isinstance(result, dict):
        raise ValueError("unexpected initial state")
    return result


def _solve(
    x: dict[str, Any], memory: dict[str, Any], *, _initial: bool = False
) -> dict[str, Any] | tuple[Any, ...]:
    try:
        if len(x["menu"]) > 6 or len(x["tables"]) > 6:
            return {"hold": "computational limit"}
        units, parents, cases, bridges, fields = _decode(x["tables"])
        if len(units) > 6 or len(parents) > 3:
            return {"hold": "computational limit"}
        x = dict(x, cases=cases)
        rule, use = resolve(x, memory)
        if "hold" in rule:
            return rule
        if coverage(x) not in ("closed", "fragment", "filtered"):
            return {"hold": "missing population"}
        if coverage(x) == "closed":
            if parents and not bridges:
                return {"hold": "missing relationship"}
            paths = _joins(parents, units, bridges)
        else:
            paths = [({(p, u) for p, t, _ in parents for u, _, a, _, _ in units if t < a}, [])]
        if not paths:
            return {"hold": "missing relationship"}
        worlds = {}
        unfiltered: dict[str, list[Any]] = {}
        routes = []
        for edges, route in paths:
            routes.append(route)
            data = {
                "units": units,
                "parents": parents,
                "edges": [list(e) for e in sorted(edges)],
                "end": x["end"],
            }
            matches = _assignments(data)
            for links in matches:
                if any(
                    {u: p for p, u in links}.get(k) != v for k, v in x.get("bindings", {}).items()
                ):
                    continue
                tests = {
                    o["id"]: any(p == o["test"][0] and o["test"][1] in (u, "*") for p, u in links)
                    for o in x["menu"]
                }
                for mask in rule["masks"]:
                    row = _row(rule, mask, data, links)
                    for ident, metric, threshold, earlier in x["prior"]:
                        row["prior" + ident] = int((row[metric] >= threshold) != earlier)
                    w = [mask, sorted([list(pair) for pair in links])]
                    key = digest(w)
                    unfiltered[key] = [w, row, tests]
                    if all(
                        v == "unknown" or tests[k] == (v == "yes") for k, v in x["answers"].items()
                    ):
                        worlds[key] = unfiltered[key]
        if not worlds:
            return {"hold": "conflict"}
        states = list(worlds.values())
        choices = sorted(
            (o for o in x["menu"] if o["id"] not in x["answers"]), key=lambda o: o["id"]
        )
        if _initial:
            return list(unfiltered.values()), units, rule
        if x.get("directory"):
            from .search import choose

            start = dict(
                x,
                answers={},
                bindings={},
                acquired={},
                now=0,
                budget=2,
                papers=[p for p in x["papers"] if not p["id"].startswith("book_")],
            )
            initial = _solve(start, memory, _initial=True)
            if isinstance(initial, dict):
                return initial
            pool, original, policy = initial
            ask = choose(x, pool, original, policy, states[0])
        elif "objective" in x:
            from .investigation import next_read, plan

            ask = next_read(x, plan(x, list(unfiltered.values())))
        else:
            _, ask = _strategy(x, states, choices, x["now"], x["budget"])
        if ask:
            return {"ask": ask}
        values = _claims(states)
        disputed = [k for k, v in values.items() if len(v) > 1]
        why = []
        if len(rule["masks"]) > 1:
            why.append("policy choice")
        if len({digest(w[1]) for w, _, _ in states}) > 1:
            why.append("missing transfer evidence")
        if disputed and choices:
            why.append("budget exhausted" if not x["budget"] else "no guaranteed timely gain")
        return {
            "rule": rule,
            "worlds": [w for w, _, _ in states],
            "claims": values,
            "learning": use,
            "fields": fields,
            "routes": routes,
            "distinction": separator(rule["masks"]),
            "unresolved": why,
            "evidence": digest({k: v for k, v in x.items() if k != "cases"}),
        }
    except (ValueError, TypeError, KeyError, IndexError):
        return {"hold": "unrecognized materials"}
