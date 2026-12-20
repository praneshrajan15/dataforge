"""Standalone dispatch benchmark entrant. Only the judge supplies pages and outcomes."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, localcontext
from functools import cache
from typing import Any

from native import Database, bytes_of, checksum, unpack

Document = dict[str, Any]
Row = dict[str, str]
Bundle = frozenset[str]
Table = tuple[str, ...]


@dataclass(frozen=True)
class _Inputs:
    """Minimum missing roles and consistent assumptions along one forecast path."""

    tables: frozenset[Table] = frozenset()
    bindings: frozenset[tuple[str, str]] = frozenset()


_EMPTY = _Inputs()


class _Index(Database):
    """Adapt the native temporal tables to a partially delivered collection."""

    def __init__(self, permit: Document, packet: Document, rows: list[Row]) -> None:
        self.permit = permit
        self.column = permit["column"]
        self.now = permit["as_of"]
        charter = unpack(packet["charter"], permit["root"])
        if any(charter[k] != permit[k] for k in ("as_of", "reader", "column", "edition")):
            raise ValueError("wrong edition")
        anchors = [{k: v for k, v in row.items() if k != self.column} for row in rows]
        if checksum(bytes_of(anchors)) != charter["anchors"]:
            raise ValueError("wrong protected values")
        self.catalog = charter["catalog"]
        self.files = set(charter["files"])
        first, *controls = charter["text"].splitlines()
        self.identity, self.date = re.fullmatch(
            r"Identify records by (\w+) and date them by (\w+)\.", first
        ).groups()
        self.permissions = {}
        self.required = {}
        for line in controls:
            if " may issue " in line:
                issuer, powers = line[:-1].split(" may issue ")
                roles, end = powers.split(" through ")
                if int(end) >= self.now:
                    self.permissions[issuer] = set(roles.split(", "))
            else:
                channel, end, refs = re.fullmatch(
                    r"All (\w+) decisions must be registered here\. Through (\d+) we recorded (.+)\.",
                    line,
                ).groups()
                if int(end) >= self.now:
                    self.required[channel] = set() if refs == "none" else set(refs.split(", "))
        self.tables = defaultdict(list)
        self.registers = defaultdict(set)
        self.primary = set()
        self.available = set()
        for material in packet["materials"]:
            self.insert(material)
        if not self.primary <= self.files <= self.primary.union(self.catalog):
            raise ValueError("unlisted primary")
        self.outstanding = self.files - self.primary

    def missing(self, row: Row) -> Bundle:
        """Return all unread primary pages that might govern this record."""
        return frozenset(
            ref
            for ref in self.outstanding
            if all(not row[k] or row[k] == v for k, v in self.catalog[ref]["scope"].items())
        )


def assess(grant: Document, packet: Document, rows: list[Row]) -> list[Document]:
    """Run the native signed temporal lookup, withholding cases with incomplete scope."""
    db = _Index(grant, packet, rows)
    results = []
    for row in rows:
        result = db.solve(row)
        missing = db.missing(row)
        if missing:
            result.update(
                action="hold", new=row[db.column], needs=sorted(missing.union(result["needs"]))
            )
        results.append(result)
    return results


class _Forecast:
    """Estimate possible completions without imputing any missing decision."""

    def __init__(self, db: _Index, row: Row) -> None:
        self.db = db
        self.day = int(row[db.date])
        self.old = row[db.column]
        self.primary = db.missing(row)
        self.values = {k: v for k, v in row.items() if k != db.column}
        self.indeterminate = {k for k, v in self.values.items() if not v}
        self.requires_override = True
        # Resolve complete joins in layers. A missing field in one alternative
        # need not matter once another condition definitively rules it out.
        unresolved = {t[1] for t in db.tables if t[0] == "aliases"}
        for _ in range(16):
            layer = {}
            for name in unresolved:
                known, pending = self._lookup(("aliases", name))
                if len(known) > 1:
                    self.indeterminate.add(name)
                elif known and not pending:
                    layer.update(known[0])
            if not layer:
                break
            self.values.update(layer)
            unresolved.difference_update(layer)

    def _lookup(self, table: str | Table, inputs: _Inputs = _EMPTY) -> tuple[list, list]:
        values = self.values | dict(inputs.bindings) if inputs.bindings else self.values
        known, possible = [], []
        for start, end, scope, _, _, payload in self.db.tables.get(table, ()):
            if not start <= self.day < end:
                continue
            if any(values.get(k) and values[k] != v for k, v in scope.items()):
                continue
            if all(values.get(k) for k in scope):
                known.append(payload)
            else:
                possible.append((scope, payload))
        return known, possible

    def _stuck(self, scope: Row, inputs: _Inputs = _EMPTY) -> bool:
        """Detect predicates no future page can resolve or rule out."""
        bound = dict(inputs.bindings)
        return not self.primary or all(
            self.values.get(k) or k in self.indeterminate or k in bound for k in scope
        )

    def _inputs(self, scope: Row, needed: _Inputs) -> _Inputs | None:
        """Find a lower bound on distinct missing CSV roles to match a predicate.

        A table can supply many records but only one output role. Count a new
        alias table only if no currently possible producer has the wanted value.
        Shared inputs count once, even across a notice, reading and calibration.
        """
        tables = set(needed.tables)
        bound = dict(needed.bindings)
        for key, value in scope.items():
            if self.values.get(key):
                continue
            if key in self.indeterminate or not self.primary or bound.get(key, value) != value:
                return None
            bound[key] = value
            known, pending = self._lookup(("aliases", key))
            if known and known[0][key] != value:
                return None
            if not known and not any(item[key] == value for _, item in pending):
                tables.add(("aliases", key))
        if len(tables) > len(self.primary):
            return None
        return _Inputs(frozenset(tables), frozenset(bound.items()))

    def _sources(self, table: Table, needed: _Inputs) -> Iterator[tuple[Row | None, _Inputs]]:
        """Yield viable visible sources and, if there is room, a future source."""
        fixed, pending = self._lookup(table, needed)
        if len(fixed) > 1 or any(self._stuck(scope, needed) for scope, _ in pending):
            return
        if fixed:
            yield fixed[0], needed
            return
        for scope, entry in pending:
            if (inputs := self._inputs(scope, needed)) is not None:
                yield entry, inputs
        if len(needed.tables) < len(self.primary):
            yield None, _Inputs(needed.tables.union({table}), needed.bindings)

    def _permitted(self, desired: str) -> bool:
        if desired == self.old:
            return True
        effects = self.db.permit["effects"]
        permitted = ("replace" if self.old else "fill") in effects
        return permitted and (bool(desired) or "clear" in effects)

    def _default_possible(self, clause: str, elections: list[str], needed: _Inputs) -> bool:
        col = self.db.column
        if clause == f"leave {col} blank":
            return self._permitted("")
        if clause == f"{col} is optional":
            return bool(elections) and not self.old
        if re.fullmatch(rf"take {col} from \w+", clause):
            table = ("history", clause.split()[-1])
            return any(
                item is None or self._permitted(item[col])
                for item, _ in self._sources(table, needed)
            )
        measurement = re.fullmatch(rf"calculate {col} in (\w+) from (\w+)", clause)
        if not measurement:
            return False
        unit, name = measurement.groups()
        for sample, inputs in self._sources(("readings", name), needed):
            if sample is None:
                # A missing reading and a missing calibration need separate pages.
                if len(inputs.tables) < len(self.primary):
                    return True
                tables = [t for t in self.db.tables if t[0] == "scale" and t[-1] == unit]
            else:
                if sample["unit"] != unit or Decimal(sample["rate"]) <= 0:
                    continue
                tables = [("scale", sample["instrument"], sample["lot"], unit)]
            for table in tables:
                for scale, _ in self._sources(table, inputs):
                    if scale is None:
                        return True
                    factor = Decimal(scale["factor"])
                    if factor <= 0 or Decimal(scale["uncertainty"]) > Decimal(scale["tolerance"]):
                        continue
                    if sample is None:
                        return True
                    with localcontext() as context:
                        context.prec = 96
                        amount = Decimal(sample["raw"]) * Decimal(sample["rate"]) * factor
                        value = f"{amount:.{int(scale['places'])}f}"
                        if amount == Decimal(value) and self._permitted(value):
                            return True
        return False

    def _bundle(self, clause: str, channels: list[str], needed: _Inputs) -> Bundle | None:
        col = self.db.column
        if not (
            clause == f"leave {col} blank"
            or (clause == f"{col} is optional" and channels)
            or re.fullmatch(rf"take {col} from \w+|calculate {col} in \w+ from \w+", clause)
        ):
            return None
        missing = set()
        fixed, ambiguous = [], []
        for channel in channels:
            register = self.db.required.get(channel)
            found = self.db.registers[channel]
            if register is None or not found <= register:
                return None
            missing.update(register - found)
            matches, pending = self._lookup(("decisions", channel), needed)
            fixed.extend(matches)
            ambiguous.extend(pending)
        if len(fixed) > 1 or any(self._stuck(scope, needed) for scope, _ in ambiguous):
            return None
        if fixed:
            if not self._permitted(fixed[0][col]):
                return None
            self.requires_override = False
        elif self._default_possible(clause, channels, needed):
            self.requires_override = False
        elif not missing and not any(
            self._permitted(item[col]) and self._inputs(scope, needed) is not None
            for scope, item in ambiguous
        ):
            return None
        return self.primary.union(missing)

    def alternatives(self) -> list[Bundle | None]:
        """Account for possible notices unlocked by a still-hidden derived key."""
        fixed, pending = self._lookup("policy")
        if len(fixed) > 1 or any(self._stuck(scope) for scope, _ in pending):
            return []
        if fixed:
            return [self._bundle(*fixed[0], _EMPTY)]
        options = []
        for scope, rule in pending:
            needed = self._inputs(scope, _EMPTY)
            options.append(self._bundle(*rule, needed) if needed is not None else None)
        return options


def _estimate(
    history: list[Document], primary: bool, firm: bool, cost: int, size: int
) -> tuple[float, float]:
    """Smooth delivery and observed immediate yield using similar past requests."""
    delivered, attempts = 2.0, 3.0
    impact, exposures = 1.0, 2.0
    for event in history:
        weight = (1 if event["primary"] == primary else 0.25) / (1 + abs(cost - event["cost"]))
        weight *= (1 + min(size, event["size"])) / (1 + max(size, event["size"]))
        if not event["firm"]:
            attempts += weight
            if event["success"]:
                delivered += weight
        if event["success"]:
            weight *= 1 if firm == event["firm"] else 0.5
            exposures += weight
            impact += weight * event["gain"] / max(1, event["size"])
    return (1.0 if firm else delivered / attempts), impact / exposures


def choose(
    grant: Document,
    packet: Document,
    rows: list[Row],
    tried: dict[str, bool],
    history: list[Document],
) -> str | None:
    """Pick the first move of an adaptive request plan, replanning after every answer.

    The robust floor covers complete *page sets* under delivery failures. Contents
    can still reveal disagreement, unavailable channels, or invalid measurements.
    Only the separate receiver decides whether any row is actually supported.
    """
    slots = min(
        grant.get("queries", 0) - len(tried),
        grant["limit"] - len(packet["materials"]) - sum(not ok for ok in tried.values()),
    )
    if slots <= 0:
        return None
    db = _Index(grant, packet, rows)
    catalog = db.catalog
    allowance = min(grant["budget"], grant["expires"] - grant["as_of"])
    budget = allowance - sum(catalog[k]["cost"] for k in tried)
    if budget <= 0:
        return None
    allowed = set(grant["available"]).difference(tried, db.available)
    groups = []
    for row in rows:
        case = _Forecast(db, row)
        if not case.primary <= allowed:
            continue
        options = case.alternatives()
        valid = [
            need
            for need in options
            if need
            and need <= allowed
            and len(need) <= slots
            and sum(catalog[k]["cost"] for k in need) <= budget
        ]
        if valid:
            groups.append((valid, len(options), case.primary, case.requires_override))
    if not groups:
        return None

    names = sorted({k for valid, *_ in groups for need in valid for k in need})
    if len(names) > 12:
        raise ValueError("trial search bound")
    bits = {k: 1 << i for i, k in enumerate(names)}
    count = 1 << len(names)
    robust, value, useful = [0] * count, [0.0] * count, [0] * count
    # Branch on the identity of the governing notice when all its primary
    # documents arrive. Model the plausible notices as equiprobable. Cap the
    # joint state space at the size of a twelve-page delivery search. Beyond
    # that, require all plausible registers for worst-case coverage.
    reveals = []
    states = 1
    for page_id in names:
        states *= 2 if catalog[page_id]["firm"] else 3
    for options, total, primary, _ in groups:
        union = 0
        outcomes = Counter()
        for need in options:
            mask = sum(bits[k] for k in need)
            union |= mask
            outcomes[mask] += 1
            useful[mask] = mask
        if len(options) < total:
            outcomes[count] = total - len(options)  # impossible branch, outside the page set
        if len(outcomes) > 1 and states * (1 + len(outcomes)) <= 3**12:
            states *= 1 + len(outcomes)
            reveals.append((sum(bits[k] for k in primary), outcomes, total))
            continue
        for mask, frequency in outcomes.items():
            if mask != count:
                value[mask] += frequency / total
        if len(options) == total:
            robust[union] += 1

    prices, chances, priority = {}, {}, {}
    firm = 0
    spent = [0] * count
    for name, bit in bits.items():
        page = catalog[name]
        affected = [
            forced for paths, _, _, forced in groups if any(name in need for need in paths)
        ]
        size = len(affected)
        primary = name in db.files
        prices[bit] = page["cost"]
        chances[bit], yield_rate = _estimate(history, primary, page["firm"], page["cost"], size)
        if page["firm"]:
            firm |= bit
        # Break equal forecasts in favor of evidence with a viable default.
        # A nonempty optional value, for instance, may need a positive election.
        viable = 1 - sum(affected) / size
        priority[bit] = (viable, primary, size / page["cost"], yield_rate, -page["cost"])
        # Subset sums give a constant-time terminal score for each delivered set.
        for mask in range(count):
            if mask & bit:
                robust[mask] += robust[mask ^ bit]
                value[mask] += value[mask ^ bit]
                useful[mask] |= useful[mask ^ bit]
                spent[mask] += page["cost"]

    order = sorted(priority, key=priority.get, reverse=True)
    initial = (0,) * len(reveals)

    def observations(won: int, seen: tuple[int, ...]) -> list[tuple[tuple[int, ...], float]]:
        for i, (unlock, outcomes, total) in enumerate(reveals):
            if not seen[i] and unlock & won == unlock:
                return [
                    (seen[:i] + (need,) + seen[i + 1 :], frequency / total)
                    for need, frequency in outcomes.items()
                ]
        return []

    def settled(won: int, seen: tuple[int, ...]) -> int:
        return sum(need != 0 and need & won == need for need in seen)

    @cache
    def reserve(won: int, seen: tuple[int, ...]) -> int:
        # Every nonfirm request may fail. Find the best attainable minimum
        # across identity revelations using firm pages alone.
        if branches := observations(won, seen):
            return min(reserve(won, state) for state, _ in branches)
        best = robust[won] + settled(won, seen)
        if won.bit_count() < slots:
            for bit in order:
                if bit & firm and not bit & won and spent[won | bit] <= budget:
                    best = max(best, reserve(won | bit, seen))
        return best

    floor = reserve(0, initial)
    reserve.cache_clear()
    impossible = (-float("inf"), 0.0, 0)

    @cache
    def search(won: int, used: int, seen: tuple[int, ...]) -> tuple[float, float, int]:
        # Enforce the same root floor in *every* possible delivery branch.
        # Once covered, a success branch can invest its spare budget freely.
        left = (count - 1) ^ used
        if robust[won | (left & firm)] + len(seen) < floor:
            return impossible
        if branches := observations(won, seen):
            gain, cost = 0.0, 0.0
            for state, probability in branches:
                score, expense, _ = search(won, used, state)
                if score < 0:
                    return impossible
                gain += probability * score
                cost += probability * expense
            return gain, cost, 0
        extra = settled(won, seen) if seen else 0
        best = (value[won] + extra, 0.0, 0) if robust[won] + extra >= floor else impossible
        if used.bit_count() == slots:
            return best
        live = useful[won | left] & left
        for bit in order:
            if not bit & live or spent[used | bit] > budget:
                continue
            chance = chances[bit]
            if bit & firm:
                gain, cost, _ = search(won | bit, used | bit, seen)
            else:
                failed, wasted, _ = search(won, used | bit, seen)
                if failed < 0:
                    continue
                passed, invested, _ = search(won | bit, used | bit, seen)
                gain = chance * passed + (1 - chance) * failed
                cost = chance * invested + (1 - chance) * wasted
            candidate = (gain, cost - prices[bit], bit)
            if gain > best[0] + 1e-10 or (
                abs(gain - best[0]) <= 1e-10 and candidate[1] > best[1] + 1e-10
            ):
                best = candidate
        return best

    _, _, first = search(0, 0, initial)
    search.cache_clear()
    return names[first.bit_length() - 1] if first else None
