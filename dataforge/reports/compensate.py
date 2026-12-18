"""Construct a reviewable inverse revision from an approved independent edit."""

from __future__ import annotations

import csv
import io
from datetime import date

from pydantic import Field

from .contract import Cell, Contract, Hold, Name, Record, Rule, reconcile
from .publication import Edition, Hash
from .receiver import Key, parse
from .stage import digest


class IndependentEdit(Record):
    """Separate steward decision. Disjoint keys alone cannot prove independence."""

    series: Name
    period: date
    justification: str = Field(min_length=1, max_length=256)


class Subsequent(Record):
    """One separately reviewed and independently authorized successor."""

    predecessor: str
    version: str
    sha256: Hash
    edition: str = Field(min_length=1, max_length=128)
    independent: tuple[IndependentEdit, ...] = Field(min_length=1, max_length=10000)


def compensate(
    policy: Contract,
    issued: bytes,
    source: bytes,
    delivered: Edition,
    current: Edition,
    review: Subsequent,
) -> tuple[Contract, bytes]:
    """Produce a new contract for local re-approval, never force an old version over a new one."""
    plan = reconcile(policy, issued, source)
    before, after, live = parse(issued), parse(delivered.body), parse(current.body)
    if (
        review.predecessor != delivered.version
        or review.version != current.version
        or delivered.version == current.version
        or digest(current.body) != review.sha256
        or not plan.edits
        or plan.values != after
        or list(before) != list(after)
        or list(live) != list(after)
    ):
        raise Hold("Unverified lineage, result or population")
    revised = {k for k, v in live.items() if v != after[k]}
    permitted = {(i.series, i.period.isoformat()) for i in review.independent}
    excluded = {c.key for c in policy.roster if c.rule}
    for deps in plan.dependencies.values():
        excluded.update(deps)
    if revised != permitted or len(permitted) != len(review.independent) or revised & excluded:
        raise Hold("Overlapping or unreviewed edit")

    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["series", "period", "value"])
    cells = []
    for cell in policy.roster:
        key: Key = cell.key
        rule = None
        if key in plan.edits:
            writer.writerow([*key, before[key]])
            rule = Rule(source=cell.series, op="replace", rounding="exact")
        cells.append(Cell(series=cell.series, period=cell.period, issued=live[key], rule=rule))
    inverse = Contract(
        version=1,
        feed=policy.feed,
        issuer=policy.issuer,
        basis=policy.basis,
        edition=review.edition,
        roster=tuple(cells),
        max_edits=len(plan.edits),
    )
    inputs = buf.getvalue().encode()
    result = reconcile(inverse, current.body, inputs)
    if result.values != {k: live[k] if k in revised else v for k, v in before.items()}:
        raise Hold("Inverse would not preserve the later edit")
    return inverse, inputs
