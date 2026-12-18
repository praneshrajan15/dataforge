"""Compile controlled reporting clauses to exact, testable decision tables."""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from itertools import product
from typing import Any

from ..ports import digest

# Flags: opened in period, present at close, ordinary. Gaps 32 and above
# and absent links are indistinguishable under all supported limits (0..31).
DOMAIN = tuple(product((False, True), (False, True), (False, True), range(33)))
ALL = (1 << len(DOMAIN)) - 1


def address(opened: bool, present: bool, ordinary: bool, gap: int) -> int:
    """Compute the bit for one chronological row, before aggregation."""
    return (4 * int(opened) + 2 * int(present) + int(ordinary)) * 33 + min(gap, 32)


@lru_cache(maxsize=35)
def _atom(word: str) -> int:
    names = ("opened", "present", "ordinary")
    if word in names:
        return sum(1 << i for i, t in enumerate(DOMAIN) if t[names.index(word)])
    if re.fullmatch(r"resumed(?:[0-9]|[12][0-9]|3[01])", word):
        return sum(1 << i for i, t in enumerate(DOMAIN) if t[3] <= int(word[7:]))
    raise ValueError("unknown predicate")


def compile_clause(text: str) -> str:
    """Parse without executing input. A fully consumed expression is mandatory."""
    tokens = text.replace("(", " ( ").replace(")", " ) ").split()
    if not 0 < len(tokens) <= 64:
        raise ValueError("expression bound")
    tokens.reverse()

    def expression(minimum: int = 0) -> int:
        word = tokens.pop()
        if word == "not":
            value = ALL ^ expression(3)
        elif word == "(":
            value = expression()
            if tokens.pop() != ")":
                raise ValueError("unbalanced clause")
        else:
            value = _atom(word)
        while tokens and {"or": 1, "and": 2}.get(tokens[-1], -1) >= minimum:
            op = tokens.pop()
            right = expression(3 if op == "and" else 2)
            value = value & right if op == "and" else value | right
        return value

    try:
        bits = expression()
    except IndexError:
        raise ValueError("truncated clause") from None
    if tokens:
        raise ValueError("unaccounted terms")
    return hex(bits)


def _cases(examples: list[Any]) -> list[Any]:
    # Synthesize all Boolean extensions of the two authorized observations.
    choices = []
    for values in product((0, 1), repeat=4):
        if all(values[2 * a + b] == result for a, b, result in examples):
            choices.append(
                hex(sum(1 << i for i, (a, b, _, _) in enumerate(DOMAIN) if values[2 * a + b]))
            )
    return sorted(choices)


def resolve(
    x: dict[str, Any], cache: dict[str, Any], compiler: Callable[[str], str] = compile_clause
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Find in-force documents, with no preference for the last coincident winner."""
    recipient, period = x["recipient"], x["period"]
    texts = [d for d in x["papers"] if d["issuer"] in x["powers"].get(recipient, [])]
    withdrawn = set()
    for d in texts:
        if d["text"].startswith("Withdraw "):
            target = d["text"][9:].removesuffix(".")
            if not any(
                p["id"] == target and p["issuer"] == d["issuer"] and p["at"] < d["at"]
                for p in texts
            ):
                return {"hold": "invalid withdrawal"}, {}
            withdrawn.add(target)
    governing, findings = [], []
    for d in texts:
        line = d["text"]
        if d["id"] in withdrawn or line.startswith("Withdraw "):
            continue
        if line.startswith("Finding "):
            finding = re.fullmatch(
                r"Finding under (\w+): opened ([01]) present ([01]) counted ([01])\.", line
            )
            if not finding:
                return {"hold": "unknown finding"}, {}
            findings.append((finding[1], d, list(map(int, finding.groups()[1:]))))
            continue
        if line.startswith("Waiver "):
            case = re.fullmatch(r"Waiver (\w+) (\d+) for (\w+): (.+)\.", line)
            if not case:
                return {"hold": "unknown waiver"}, {}
            if case[3] != recipient or int(case[2]) != period:
                continue
            # A one-case instruction is never generalized.
            return {"hold": "case exception"}, {}
        m = re.fullmatch(
            r"(Policy|Precedent) for (\w+) from (\d+): count (sites|units) where (.+)\.", line
        )
        if not m:
            scope = re.match(r"^(Policy|Precedent) for (\w+)(?: |:)", line)
            if scope and scope[2] != recipient:
                continue
            return {"hold": "unresolved authority"}, {}
        if m[2] == recipient and int(m[3]) <= period:
            governing.append((int(m[3]), d, m[4], m[5]))
    if not governing:
        return {"hold": "missing authority"}, {}
    since = max(g[0] for g in governing)
    current = [g for g in governing if g[0] == since]
    examples = list(x["cases"])
    findings_used = []
    for name, paper, ruling in findings:
        for _, policy, _, clause in current:
            if policy["id"] != name:
                continue
            if (
                policy["issuer"] != paper["issuer"]
                or paper["at"] < policy["at"]
                or clause != "decided by opening and presence"
            ):
                return {"hold": "unscoped finding"}, {}
            examples.append(ruling)
            findings_used.append(paper)
    dependency = [x["powers"], recipient, current, x["cases"]]
    if findings_used:
        dependency.append(findings_used)
    key = digest(dependency)
    if key in cache:
        return cache[key], {"key": key, "hit": True}
    try:
        semantics = [
            (
                unit,
                _cases(examples) if text == "decided by opening and presence" else [compiler(text)],
            )
            for _, _, unit, text in current
        ]
    except ValueError:
        return {"hold": "unsupported clause"}, {}
    grain, masks = semantics[0]
    if not masks or any(t != semantics[0] for t in semantics):
        return {"hold": "conflict"}, {}
    citations = [d["id"] for _, d, _, _ in current] + [p["id"] for p in findings_used]
    rule = {"grain": grain, "masks": masks, "since": since, "citations": sorted(citations)}
    return rule, {"key": key, "hit": False}


def separator(masks: list[str]) -> dict[str, Any]:
    """Find the smallest counterexample to a proposed generalization."""
    if len(masks) < 2:
        return {}
    for i, (a, b, normal, gap) in enumerate(DOMAIN):
        if len({(int(v, 16) >> i) & 1 for v in masks}) > 1:
            return {"opened": a, "present": b, "ordinary": normal, "interruption": gap}
    raise ValueError("no distinction")
