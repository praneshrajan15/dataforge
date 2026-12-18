"""Recipient-only proof checker. No imports from proposer code or the reference judge."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from itertools import permutations, product
from typing import Any

from ..certify import _match
from ..ports import digest, require, wire


def _meaning(sentence: str, cases: list[Any]) -> list[Any]:
    if sentence == "decided by opening and presence":
        legal = []
        for bits in range(16):
            if all((bits >> (2 * a + b)) & 1 == value for a, b, value in cases):
                legal.append(hex(sum(1 << i for i in range(264) if bits & (1 << (i // 66)))))
        return sorted(legal)
    require(re.fullmatch(r"[a-z0-9() ]{1,768}", sentence), "outside language")
    try:
        root = ast.parse(sentence, mode="eval").body
    except SyntaxError:
        raise ValueError("unaccounted clause") from None

    def apply(node: ast.AST) -> set[int]:
        if isinstance(node, ast.Name):
            name = node.id
            if name in ("opened", "present", "ordinary"):
                divisor = {"opened": 132, "present": 66, "ordinary": 33}[name]
                return {i for i in range(264) if i // divisor % 2}
            require(re.fullmatch("resumed([0-9]|[12][0-9]|3[01])", name), "unknown term")
            return {i for i in range(264) if i % 33 <= int(name[7:])}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return set(range(264)) - apply(node.operand)
        if not isinstance(node, ast.BoolOp):
            raise ValueError("unaccounted clause")
        operands = [apply(q) for q in node.values]
        return (set.intersection if isinstance(node.op, ast.And) else set.union)(*operands)

    return [hex(sum(2**i for i in apply(root)))]


def _scope(x: dict[str, Any], cases: list[Any]) -> tuple[Any, ...]:
    applicable = []
    findings = []
    ids = {}
    revoked = set()
    for paper in sorted(x["papers"], key=lambda p: p["at"]):
        name, author, line = paper["id"], paper["issuer"], paper["text"]
        require(name not in ids and paper["at"] <= x["asof"], "unverified inventory")
        ids[name] = paper
        if author not in x["powers"][x["recipient"]]:
            continue
        if line.startswith("Withdraw "):
            require(line.endswith("."), "invalid withdrawal")
            old = ids[line[9:-1]]
            require(
                old["issuer"] == author
                and old["at"] < paper["at"]
                and not old["text"].startswith("Withdraw "),
                "invalid withdrawal",
            )
            revoked.add(old["id"])
    for paper in ids.values():
        if paper["issuer"] not in x["powers"][x["recipient"]] or paper["id"] in revoked:
            continue
        line = paper["text"]
        if line.startswith("Withdraw "):
            continue
        title, rest = line.split(": ", 1)
        tokens = title.split()
        require(rest.endswith("."), "unclosed instrument")
        if tokens[0] == "Finding":
            (opened, a, present, b, counted, c) = rest[:-1].split()
            require(
                len(tokens) == 3
                and tokens[1] == "under"
                and (opened, present, counted) == ("opened", "present", "counted")
                and {a, b, c} <= {"0", "1"},
                "invalid finding",
            )
            findings.append((tokens[2], paper, [int(a), int(b), int(c)]))
            continue
        if tokens[0] == "Waiver":
            require(
                len(tokens) == 5
                and tokens[3] == "for"
                and (tokens[4] != x["recipient"] or int(tokens[2]) != x["period"]),
                "case review",
            )
            continue
        require(
            tokens[0] in ("Policy", "Precedent") and tokens[1] == "for", "unrecognized authority"
        )
        if tokens[2] != x["recipient"]:
            continue
        require(len(tokens) == 5 and tokens[3] == "from", "missing date")
        since = int(tokens[4])
        if since <= x["period"]:
            what, grain, where, text = rest[:-1].split(" ", 3)
            require(
                (what, where) == ("count", "where") and grain in ("sites", "units"), "unknown count"
            )
            applicable.append((since, paper, grain, text))
    require(applicable, "missing authority")
    since = max(a[0] for a in applicable)
    current = [a for a in applicable if a[0] == since]
    selected = {p["id"]: p for _, p, _, _ in current}
    attachments = []
    history = cases[:]
    for target, paper, ruling in findings:
        if target in selected:
            binding = selected[target]
            require(
                binding["text"].endswith(" where decided by opening and presence.")
                and binding["at"] <= paper["at"]
                and binding["issuer"] == paper["issuer"],
                "unscoped finding",
            )
            history.append(ruling)
            attachments.append(paper)
    masks = [_meaning(text, history) for _, _, _, text in current]
    require(
        masks[0] and all(m == masks[0] for m in masks) and len({a[2] for a in current}) == 1,
        "contradiction",
    )
    rule = {
        "grain": current[0][2],
        "masks": masks[0],
        "since": since,
        "citations": sorted([*selected, *(p["id"] for p in attachments)]),
    }
    key = [x["powers"], x["recipient"], current, cases]
    if attachments:
        key.append(attachments)
    return rule, digest(key)


def _inventory(
    x: dict[str, Any],
) -> tuple[list[Any], list[Any], list[Any], dict[str, Any], dict[str, Any]]:
    schemas = (
        ("ticket serial", "branch venue", "began admitted", "ended through", "flag review"),
        ("origin sender", "last departed", "disposal outcome"),
        ("opened", "present", "counted"),
    )
    fields, grids, bridges = {}, {}, {}
    for key, (labels, *rows) in x["tables"].items():
        require(
            len(labels) == len(set(labels)) and all(len(r) == len(labels) for r in rows),
            "grid integrity",
        )
        if len(labels) == 2:
            require(len(rows) == len(set(map(tuple, rows))), "duplicate route")
            bridges[key] = rows
            continue
        candidates = [
            (str(i), cols)
            for i, s in enumerate(schemas)
            for cols in product(*(a.split() for a in s))
            if sorted(cols) == sorted(h.lower() for h in labels)
        ]
        ((slot, chosen),) = candidates
        require(slot not in grids, "duplicate register")
        columns = [next(h for h in labels if h.lower() == c) for c in chosen]
        fields[slot] = [key, columns]
        grids[slot] = [[row[labels.index(h)] for h in columns] for row in rows]
    require(set(grids) == {"0", "1", "2"} and len(bridges) <= 3, "register inventory")
    require(all(all(type(v) is int and v in (0, 1) for v in r) for r in grids["2"]), "precedent")
    return grids["0"], grids["1"], grids["2"], bridges, fields


def _paths(
    x: dict[str, Any], units: list[Any], parents: list[Any], bridges: dict[str, Any]
) -> Iterator[tuple[list[Any], list[Any]]]:
    (receipt,) = [p["text"] for p in x["papers"] if p["issuer"] == x["registrar"]]
    require(receipt.startswith("Roster sealed. "), "unsealed roster")
    journal = receipt[15:]
    if journal == "Dispatch journal partial." or (
        journal.startswith("Copy of SELECT ") and " WHERE " in journal
    ):
        yield [], [[p, u] for p, t, _ in parents for u, _, a, _, _ in units if t < a]
        return
    require(journal == "Dispatch journal closed.", "incomplete population")
    require(not parents or bridges, "missing relationship")
    for order in permutations(bridges):
        for dirs in product((0, 1), repeat=len(order)):
            plan = list(zip(order, dirs, strict=True))
            relation = {p: {p} for p, _, _ in parents}
            for table, side in plan:
                next_relation: dict[str, set[str]] = {}
                for pair in bridges[table]:
                    if pair[side] not in relation:
                        break
                    next_relation.setdefault(pair[1 - side], set()).update(relation[pair[side]])
                else:
                    if next_relation or not parents:
                        relation = next_relation
                        continue
                break
            else:
                if set(relation) <= {r[0] for r in units}:
                    yield (
                        [list(item) for item in plan],
                        [[p, u] for u, origins in relation.items() for p in origins],
                    )


def certify(
    x: dict[str, Any],
    proposal: dict[str, Any],
    memory: dict[str, Any],
    *,
    explain: bool = False,
    records: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Recompute the available rules and complete feasible set before any promotion."""
    require(
        set(proposal)
        == {
            "rule",
            "worlds",
            "claims",
            "learning",
            "fields",
            "routes",
            "distinction",
            "unresolved",
            "evidence",
        }
        and proposal["evidence"] == digest(x),
        "wrong basis",
    )
    require(len(x["menu"]) <= 6 and x["registrar"] not in x["powers"][x["recipient"]], "scope")
    units, parents, cases, bridges, fields = _inventory(x)
    rule, key = _scope(x, cases)
    require(wire(rule) == wire(proposal["rule"]) and fields == proposal["fields"], "scope error")
    require(
        proposal["learning"] == {"key": key, "hit": key in memory}
        and (key not in memory or memory[key] == rule),
        "invalid reuse",
    )
    gap = proposal["distinction"]
    if len(rule["masks"]) > 1:
        require(
            set(gap) == {"opened", "present", "ordinary", "interruption"}
            and all(type(gap[k]) is bool for k in ("opened", "present", "ordinary"))
            and type(gap["interruption"]) is int
            and 0 <= gap["interruption"] <= 32,
            "bad witness",
        )
        i = 132 * gap["opened"] + 66 * gap["present"] + 33 * gap["ordinary"] + gap["interruption"]
        require(len({(int(m, 16) >> i) & 1 for m in rule["masks"]}) == 2, "no distinction")
    else:
        require(not gap, "spurious distinction")
    plans: list[bytes] = []
    states: set[bytes] = set()
    support: dict[str, set[int]] = {}
    values = {}
    tests = {o["id"]: o["test"] for o in x["menu"]}
    predicates = [(tests[k], a == "yes") for k, a in x["answers"].items() if a != "unknown"]
    for plan, edges in _paths(x, units, parents, bridges):
        plans.append(wire(plan))
        data = {"units": units, "parents": parents, "end": x["end"], "edges": edges}
        for assignment in _match(data, predicates):
            if any(
                {u: p for p, u in assignment}.get(k) != v for k, v in x.get("bindings", {}).items()
            ):
                continue
            interruption = {u: t for p, u in assignment for q, t, _ in parents if p == q}
            for mask in rule["masks"]:
                states.add(wire([mask, sorted(assignment)]))
                eligible = []
                row = {}
                for u, s, a, b, f in units:
                    gap = min(32, a - interruption[u] - 1) if u in interruption else 32
                    bit = (
                        132 * (1 <= a <= x["end"]) + 66 * (a <= x["end"] <= b) + 33 * (1 - f) + gap
                    )
                    row["member" + u] = int(mask, 16) >> bit & 1
                    if row["member" + u]:
                        eligible.append((u, s))
                dimension = 1 if rule["grain"] == "sites" else 0
                row["total"] = len({r[dimension] for r in eligible})
                for s in {r[1] for r in units}:
                    row["site" + s] = len({r[dimension] for r in eligible if r[1] == s})
                for ident, metric, threshold, old in x["prior"]:
                    require(
                        "prior" + ident not in row
                        and not metric.startswith("prior")
                        and type(old) is bool
                        and type(threshold) is int,
                        "prior conflict",
                    )
                    row["prior" + ident] = int((row[metric] < threshold) == old)
                if explain:
                    values[wire([mask, sorted(assignment)])] = row
                for k, v in row.items():
                    support.setdefault(k, set()).add(v)
    require(
        states and sorted(plans) == sorted(map(wire, proposal["routes"])), "missing relationship"
    )
    require(
        sorted(states) == sorted(wire([m, sorted(links)]) for m, links in proposal["worlds"]),
        "incomplete possibilities",
    )
    require(
        wire({k: sorted(v) for k, v in support.items()})
        == wire({k: sorted(v) for k, v in proposal["claims"].items()}),
        "unsupported conclusion",
    )
    causes = []
    if len(rule["masks"]) > 1:
        causes.append("policy choice")
    if len({wire(sorted(pairs)) for _, pairs in proposal["worlds"]}) > 1:
        causes.append("missing transfer evidence")
    if any(len(v) > 1 for v in support.values()) and tests.keys() - x["answers"].keys():
        causes.append("budget exhausted" if not x["budget"] else "no guaranteed timely gain")
    require(causes == proposal["unresolved"], "unverified explanation")
    if explain:
        if records is not None:
            from .sufficiency import distinguish, questions

            worlds = proposal["worlds"]
            rows = [values[wire([m, sorted(links)])] for m, links in worlds]
            metrics = [k for k, v in support.items() if k.startswith("prior") and len(v) > 1]
            records.update(distinguish(worlds, rows, metrics, x["menu"]))
            records["supplementary"] = questions(worlds, rows, metrics, units, parents)
        return examples(proposal, values)
    return None


def examples(proof: dict[str, Any], values: dict[bytes, dict[str, Any]]) -> dict[str, Any]:
    """Find closest opposing worlds for each unresolved output, preserving correlations."""
    worlds = proof["worlds"]
    rows = [values[wire([m, sorted(links)])] for m, links in worlds]
    identities = [dict(links) for _, links in worlds]
    out = {}
    for metric, options in proof["claims"].items():
        if len(options) < 2:
            continue
        by_value = {str(v): next(i for i, r in enumerate(rows) if r[metric] == v) for v in options}
        best = None
        witness = {}
        for i, (m, _) in enumerate(worlds):
            for j in range(i):
                if rows[i][metric] == rows[j][metric]:
                    continue
                left, right = identities[i], identities[j]
                diff = {
                    p: [left.get(p), right.get(p)]
                    for p in sorted(left.keys() | right.keys())
                    if left.get(p) != right.get(p)
                }
                other = worlds[j][0]
                # Multiple policies only arise for the four opening/presence combinations.
                bits = [
                    (a, b)
                    for a, b in product((0, 1), repeat=2)
                    if ((int(m, 16) ^ int(other, 16)) >> (132 * a + 66 * b)) & 1
                ]
                size = len(diff) + len(bits)
                if best is None or size < best:
                    best = size
                    witness = {
                        "worlds": [i, j],
                        "results": [rows[i][metric], rows[j][metric]],
                        "differingTransfers": diff,
                        "differingOpeningPresence": bits,
                    }
            if best == 1:
                break
        out[metric] = {"byValue": by_value, "closest": witness}
    return out
