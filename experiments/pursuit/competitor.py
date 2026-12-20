"""Standalone dispatch benchmark entrant. Only the judge supplies pages and outcomes."""

import re
from collections import Counter, defaultdict
from decimal import Decimal, localcontext
from functools import cache
from typing import Any

from native import Database, bytes_of, checksum, unpack

Document = dict[str, Any]
Row = dict[str, str]
Bundle = frozenset[str]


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
        self.values = {k: v or None for k, v in row.items() if k != db.column}

    def _value(self, key: str) -> str | None:
        if key not in self.values:
            self.values[key] = None  # cycles remain unresolved
            known, possible = self._lookup(("aliases", key))
            if len(known) == 1 and not possible:
                self.values[key] = known[0][key]
        return self.values[key]

    def _lookup(self, table: str | tuple[str, ...]) -> tuple[list, list]:
        known, possible = [], []
        for start, end, scope, _, _, payload in self.db.tables.get(table, ()):
            if not start <= self.day < end:
                continue
            if any(self.values.get(k) not in (None, v) for k, v in scope.items()):
                continue
            keys = [(self._value(k), v) for k, v in scope.items()]
            if all(actual == wanted for actual, wanted in keys):
                known.append(payload)
            elif all(actual in (None, wanted) for actual, wanted in keys):
                possible.append(payload)
        return known, possible

    def _permitted(self, desired: str) -> bool:
        if desired == self.old:
            return True
        effects = self.db.permit["effects"]
        permitted = ("replace" if self.old else "fill") in effects
        return permitted and (bool(desired) or "clear" in effects)

    def _default_possible(self, clause: str, elections: list[str]) -> bool:
        col = self.db.column
        if clause == f"leave {col} blank":
            return self._permitted("")
        if clause == f"{col} is optional":
            return bool(elections) and not self.old
        if re.fullmatch(rf"take {col} from \w+", clause):
            records, _ = self._lookup(("history", clause.split()[-1]))
            return not records or (len(records) == 1 and self._permitted(records[0][col]))
        measurement = re.fullmatch(rf"calculate {col} in (\w+) from (\w+)", clause)
        if not measurement:
            return False
        unit, name = measurement.groups()
        samples, _ = self._lookup(("readings", name))
        if not samples:
            return True
        if len(samples) > 1 or samples[0]["unit"] != unit:
            return False
        raw = samples[0]
        rate = Decimal(raw["rate"])
        if rate <= 0:
            return False
        scales, _ = self._lookup(("scale", raw["instrument"], raw["lot"], unit))
        if not scales:
            return True
        scale = scales[0]
        if len(scales) > 1 or Decimal(scale["uncertainty"]) > Decimal(scale["tolerance"]):
            return False
        with localcontext() as context:
            context.prec = 96
            factor = Decimal(scale["factor"])
            amount = Decimal(raw["raw"]) * rate * factor
            value = f"{amount:.{int(scale['places'])}f}"
            return factor > 0 and amount == Decimal(value) and self._permitted(value)

    def _bundle(self, clause: str, channels: list[str]) -> Bundle | None:
        missing = set()
        fixed, ambiguous = [], []
        for channel in channels:
            register = self.db.required.get(channel)
            found = self.db.registers[channel]
            if register is None or not found <= register:
                return None
            missing.update(register - found)
            matches, pending = self._lookup(("decisions", channel))
            fixed.extend(matches)
            ambiguous.extend(pending)
        if len(fixed) > 1 or (ambiguous and not self.primary):
            return None
        if fixed:
            if not self._permitted(fixed[0][self.db.column]):
                return None
        elif not missing and not ambiguous and not self._default_possible(clause, channels):
            return None
        return self.primary.union(missing)

    def alternatives(self) -> list[Bundle | None]:
        """Account for possible notices unlocked by a still-hidden derived key."""
        fixed, pending = self._lookup("policy")
        if len(fixed) > 1 or (pending and not self.primary):
            return []
        return [self._bundle(*rule) for rule in fixed or pending]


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
    budget = grant["budget"] - sum(catalog[k]["cost"] for k in tried)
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
            groups.append((valid, len(options), case.primary))
    if not groups:
        return None

    names = sorted({k for valid, _, _ in groups for need in valid for k in need})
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
    states = 3 ** len(names)
    for options, total, primary in groups:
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
        size = sum(any(name in need for need in paths) for paths, _, _ in groups)
        primary = name in db.files
        prices[bit] = page["cost"]
        chances[bit], yield_rate = _estimate(history, primary, page["firm"], page["cost"], size)
        if page["firm"]:
            firm |= bit
        priority[bit] = (primary, size / max(1, page["cost"]), yield_rate, -page["cost"])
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
