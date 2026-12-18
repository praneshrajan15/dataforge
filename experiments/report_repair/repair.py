"""One bounded revision from supplied reports, permissions and independent evidence."""

from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from discovery import Event, Key, Mapping, Point, native, observation, search, value
from proof import Decision, probes, prove
from rules import Block, weekly
from surfaces import (
    Line,
    Read,
    book_read,
    book_save,
    csv_read,
    csv_stage,
    recalc,
    sql_read,
    sql_save,
)


@dataclass(frozen=True)
class Grant:
    revision: str
    reports: tuple[str, ...]
    measures: tuple[str, ...]
    expires: int
    links: tuple[Mapping, ...]
    rights: frozenset[str]
    roster: tuple[Key, ...]
    max_edits: int = 6

    def require(self, report: str, clock: int, action: str) -> None:
        if report not in self.reports or clock >= self.expires or (
            f"{report}/{action}" not in self.rights or self.revision != "approved"
        ):
            raise Block("authority")


@dataclass(frozen=True)
class Feed:
    versions: tuple[Event, ...]
    inputs: dict[Key, Point]
    windows: dict[Key, tuple[int, tuple]]


@dataclass(frozen=True)
class Plan:
    grant: Grant
    feed: Feed
    before: dict[str, Read]
    outputs: dict[str, tuple[Line, ...]]
    amounts: dict[Key, int]
    proofs: dict[Key, Decision]
    attempts: int


def read(locations: dict, grant: Grant, clock: int) -> dict[str, Read]:
    """Each reader is usable on its own."""
    if not locations:
        raise Block("missing report")
    result = {}
    for name, pointer in locations.items():
        grant.require(name, clock, "read")
        item = {"query": sql_read, "sheet": book_read, "file": csv_read}[name](pointer)
        if tuple(item.values) != grant.roster:
            raise Block("roster")
        result[name] = item
    return result


def investigate(reports: dict[str, Read], grant: Grant, feed: Feed, method: str) -> Plan:
    """Discover by authorized lineage and live dependencies. Case names are unavailable."""
    from copy import deepcopy

    links = {m.key: m for m in grant.links}
    if (len(links) != len(grant.links) or links.keys() != feed.inputs.keys()
            or not set(links).isdisjoint(feed.windows)
            or (set(links) | set(feed.windows)) != {k for k in grant.roster if k[0] in grant.measures}):
        raise Block("source coverage")
    reference = next(iter(reports.values()))
    rows = {name: list(r.rows) for name, r in reports.items()}
    desired, proofs, attempts = {}, {}, 0
    for index, key in enumerate(grant.roster):
        series, period = key
        active = [records[index] for records in rows.values() if records]
        if series not in grant.measures:
            desired[key] = reference.values[key]
            if any(report.values[key] != desired[key] for report in reports.values()):
                raise Block("protected disagreement")
            continue
        if not "2026-06-01" <= period <= "2026-08-31":
            raise Block("period")
        if key in feed.windows:
            issued, weeks = feed.windows[key]
            if issued not in (1000, 1001) or len(weeks) != 4 or any(
                    type(n) is not int or abs(n) > 4 for n in weeks):
                raise Block("window domain")
            order = "adjust" if period < "2026-07-01" else "total"
            desired[key] = weekly(issued, weeks, order)
            for records in rows.values():
                if records:
                    records[index] = replace(records[index], issued=issued, weeks=weeks, expr=(order,))
            continue
        binding = links[key]
        included = observation(binding, feed.versions)
        point = feed.inputs[key]
        if point.included != int(included):
            raise Block("source event conflict")
        if any(r.point.b != point.b or r.point.a != point.a for r in active):
            raise Block("independent adjustment mismatch")
        old = active[0].expr if active else ()
        examples = probes(binding)
        if method == "search":
            expr, count = search(old, binding, examples)
            attempts += count
        elif method == "native":
            expr = native(binding)
        else:
            raise Block("unknown method")
        proof = prove(binding, feed.versions, point, reference.version, expr)
        proofs[key] = proof
        desired[key] = value(proof.expression, point)
        for records in rows.values():
            if records:
                row = records[index]
                # Avoid changing a correct dependency merely to reorder equivalent terms.
                try:
                    prove(binding, feed.versions, point, reference.version, row.expr)
                    use = row.expr
                except Block:
                    use = expr
                records[index] = replace(row, point=point, expr=use)
    for report in reports.values():
        if sum(v != report.values[k] for k, v in desired.items()) > grant.max_edits:
            raise Block("edit limit")
    return Plan(grant, deepcopy(feed), reports, {s: tuple(r) for s, r in rows.items()},
                desired, proofs, attempts)


def independent_preflight(plan: Plan) -> None:
    """Derive authorized values from the grant again before crossing a write boundary."""
    from proof import oracle

    bindings = {b.key: b for b in plan.grant.links}
    if (set(plan.proofs) != set(bindings) or tuple(plan.amounts) != plan.grant.roster
            or set(plan.before) != set(plan.outputs)):
        raise Block("proof population")
    for name, prior in plan.before.items():
        edits = 0
        rows = plan.outputs[name]
        if len(rows) != len(prior.rows):
            raise Block("unexpected row")
        for i, key in enumerate(plan.grant.roster):
            old = prior.rows[i] if prior.rows else None
            updated = rows[i] if rows else None
            if key[0] not in plan.grant.measures:
                if updated != old or plan.amounts[key] != prior.values[key]:
                    raise Block("protected content")
                continue
            if key in bindings:
                binding = bindings[key]
                point = plan.feed.inputs[key]
                decision = plan.proofs[key]
                checked = prove(binding, plan.feed.versions, point, next(iter(plan.before.values())).version,
                                decision.expression)
                if checked != decision:
                    raise Block("binding")
                raw = point.p if binding.field == "p" else point.q - 5
                if binding.offset:
                    raw -= point.p
                expected = oracle(binding, raw, point.b, bool(point.included))[1]
                if old:
                    if (old.point.b != point.b or old.point.a != point.a or
                            updated != replace(old, point=point, expr=updated.expr)):
                        raise Block("independent edit")
                    prove(binding, plan.feed.versions, point, prior.version, updated.expr)
            else:
                base, terms = plan.feed.windows[key]
                order = "total" if key[1] >= "2026-07-01" else "adjust"
                expected = weekly(base, terms, order)
                if old and updated != replace(old, issued=base, weeks=terms, expr=(order,)):
                    raise Block("weekly dependencies")
            if expected != plan.amounts[key]:
                raise Block("amount lacks support")
            edits += int(expected != prior.values[key] or updated != old)
        if edits > plan.grant.max_edits:
            raise Block("edit budget")


def stage_all(directory: Path, plan: Plan, locations: dict, now: int) -> dict:
    """Stage only on disposable copies. Hold publication until all proofs are rebound."""
    if read(locations, plan.grant, now) != plan.before:
        raise Block("stale before staging")
    independent_preflight(plan)
    tentative = dict(locations)
    for name, before in plan.before.items():
        rows = plan.outputs[name]
        if before.rows == rows and before.values == plan.amounts:
            continue
        plan.grant.require(name, now, "edit")
        if name == "sheet":
            path = directory / (uuid4().hex + ".xlsx")
            book_save(path, rows)
            recalc(path)
            tentative[name] = path
        elif name == "query":
            tentative[name] = sql_save(rows)
        else:
            tentative[name] = csv_stage(locations[name], directory, before, plan.amounts)
    verify_saved(plan, read(tentative, plan.grant, now))
    return tentative


def verify_saved(plan: Plan, readers: dict[str, Read]) -> None:
    """Bind the proof to every saved reference, value, protected field and reader."""
    if readers.keys() != plan.before.keys():
        raise Block("reader population")
    for name, saved in readers.items():
        if saved.values != plan.amounts or saved.rows != plan.outputs[name]:
            raise Block("saved content")
        for row in saved.rows:
            if row.key in plan.proofs:
                prior = plan.proofs[row.key]
                prove(prior.binding, plan.feed.versions, row.point, plan.before[name].version,
                      row.expr)


def publish(plan: Plan, live: dict, replacement: dict, grant: Grant, feed: Feed, now: int) -> dict:
    """Single-process edition switch. A scheduler with unpinned readers needs a fence."""
    if grant != plan.grant or feed != plan.feed or read(live, grant, now) != plan.before:
        raise Block("stale plan")
    independent_preflight(plan)
    for name, pointer in replacement.items():
        if pointer != live[name]:
            grant.require(name, now, "edit")
            grant.require(name, now, "publish")
    verify_saved(plan, read(replacement, grant, now))
    return dict(replacement)
