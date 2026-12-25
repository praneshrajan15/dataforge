"""Independent native delivery in the isolated, synthetic dispatch trial.

The broker supplies validated grants, canonical signed inputs and one priced
reply at a time. The adaptive search uses the native entrant's forecasts.
Only the separate dated lookup below may support an edit. The journal guards
the local file and reverse-order recovery, never supplying learning inputs.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from decimal import Decimal, localcontext
from pathlib import Path
from tempfile import NamedTemporaryFile

import advocate
import competitor
import rival
import steward
from native import bytes_of, checksum

from dataforge.evidence import chains, forks

Document = competitor.Document
Row = competitor.Row
Table = competitor.Table


class _UnresolvedError(Exception):
    """An open premise keeps the original value intact."""


def _decision(db: competitor._Index, row: Row, amended: bool) -> Document:
    """Resolve dated joins to a fixed point, excluding only known contradictions."""
    column = db.column
    day = int(row[db.date])
    old = row[column]
    values = {key: value for key, value in row.items() if key != column}
    citations = []
    claim: Document = {
        "key": row[db.identity],
        "old": old,
        "new": old,
        "action": "hold",
        "citations": citations,
        "channels": [],
        "needs": [],
        "questions": {},
        "reason": "unresolved",
    }

    def possible(table: str | Table) -> list:
        return [
            fact
            for fact in db.tables.get(table, ())
            if fact[0] <= day < fact[1]
            and not any(values.get(k) and values[k] != v for k, v in fact[2].items())
        ]

    def inspect(table: str | Table) -> list:
        facts = possible(table)
        citations.extend([f[3], f[4]] for f in facts)
        if any(not values.get(k) for f in facts for k in f[2]):
            raise _UnresolvedError("unknown join key")
        return [f[5] for f in facts]

    def single(table: str | Table) -> Document:
        facts = inspect(table)
        if len(facts) != 1:
            raise _UnresolvedError("missing or conflicting source")
        return facts[0]

    # Resolve aliases independently of predicate ordering. In particular a
    # blank protected field cannot eliminate an otherwise applicable rule.
    pending = {t for t in db.tables if t[0] == "aliases"}
    for _ in range(16):
        ready = {}
        for table in sorted(pending):
            candidates = possible(table)
            if len(candidates) == 1 and all(values.get(k) for k in candidates[0][2]):
                ready[table] = candidates[0]
        if not ready:
            break
        for table, fact in ready.items():
            if table[1] in values:
                raise ValueError("redefinition of a protected input")
            values.update(fact[5])
            citations.append([fact[3], fact[4]])
        pending.difference_update(ready)

    def register_pages(channels: list[str]) -> list[str]:
        missing = set()
        for name in channels:
            required = db.required.get(name)
            if required is None or not db.registers[name] <= required:
                raise _UnresolvedError("open or conflicting register")
            missing.update(required - db.registers[name])
        return sorted(missing)

    def answer() -> str:
        notices = inspect("policy")
        if len(notices) != 1:
            raise _UnresolvedError("missing or conflicting notice")
        clause, channels = notices[0]
        name = r"[A-Za-z][A-Za-z0-9_]{0,63}"
        take = re.fullmatch(rf"take {column} from ({name})", clause)
        measure = re.fullmatch(rf"calculate {column} in ({name}) from ({name})", clause)
        optional = clause == f"{column} is optional" and bool(channels)
        if not (take or measure or optional or clause == f"leave {column} blank"):
            raise _UnresolvedError("unsupported notice")

        claim["channels"] = channels
        claim["needs"] = register_pages(channels)
        if claim["needs"]:
            raise _UnresolvedError("missing registered pages")
        overrides = [entry for name in channels for entry in inspect(("decisions", name))]
        if len(overrides) > 1:
            raise _UnresolvedError("conflicting decisions")
        if overrides:
            return overrides[0][column]
        if optional and old:
            raise _UnresolvedError("explicit election required")
        if take:
            return single(("history", take[1]))[column]
        if not measure:
            return ""
        unit, source = measure.groups()
        reading = single(("readings", source))
        scale = single(("scale", reading["instrument"], reading["lot"], unit))
        rate, factor = Decimal(reading["rate"]), Decimal(scale["factor"])
        if reading["unit"] != unit or min(rate, factor) <= 0:
            raise _UnresolvedError("incompatible measurement")
        if Decimal(scale["uncertainty"]) > Decimal(scale["tolerance"]):
            raise _UnresolvedError("excessive uncertainty")
        with localcontext() as ctx:
            ctx.prec = 96
            amount = Decimal(reading["raw"]) * rate * factor
            value = f"{amount:.{int(scale['places'])}f}"
            if Decimal(value) != amount:
                raise _UnresolvedError("rounding required")
            return value

    try:
        result = answer()
        if result != old:
            effect = "amend" if amended else "replace" if old else "fill"
            allowed = db.permit["effects"]
            if effect not in allowed or (not result and "clear" not in allowed):
                raise _UnresolvedError("missing permission for edit")
            claim["effect"] = effect
        claim.update(new=result, action="preserve" if result == old else "repair", reason="supported")
    except _UnresolvedError as exc:
        claim["reason"] = str(exc)
        if claim["reason"] == "open or conflicting register":
            claim["questions"] = {"membership": claim["reason"]}

    if missing := db.missing(row):
        paths = []
        for notice in possible("policy"):
            try:
                paths.append(register_pages(notice[5][1]))
            except _UnresolvedError:
                paths.append(["unresolved"])
        claim.pop("effect", None)
        claim.update(
            action="hold",
            new=old,
            reason="unread partition",
            needs=sorted(missing),
            paths=paths,
            questions={"partition": "missing"},
        )
    return claim


def _rates(signal: rival.Signals, cfg: Document) -> tuple[float, float, float]:
    """Blend alternative-route practice with local observations and a coverage prior."""
    role = advocate._role(signal)
    mean = advocate._support(signal, cfg["episodes"], cfg["recent"], cfg["extra"])
    # Treat a feasible but as-yet untested source as a contender, even when
    # practice at another business was poor. As completed episodes accumulate
    # locally, let the business override this optimistic vote.
    peers = sum(
        any(group["signals"] == signal and group["total"] for group in episode)
        for episode in cfg["recent"]
    )
    if role not in {"default", "election"}:
        mean += (1 - mean) / (3 + peers)
    # A known-good fallback only fails on adverse new evidence. With no
    # fallback, success requires a positive override. Conditional policies
    # incorporate practice in which the name of that register was uncertain.
    high = mean if role == "default" else (3 + mean) / 4
    low = mean if role == "election" else min(1 / 3, mean / 2)
    if role == "conditional":
        low = (3 * mean + low) / 4
    return low, mean, high


def _service(cfg: Document) -> float:
    """Value the first probe when the service regime persists across exports."""
    observed = {e["success"] for e in cfg["local"] if not e["firm"]}
    if len(observed) == 1:
        return float(next(iter(observed)))
    if observed:
        return advocate._delivery(cfg["local"])
    # With equal prior odds and m repeat opportunities, a successful probe
    # can pay m+1 times. A failure lets us use the alternative on all m
    # repeats. Forecast repeats from released experience in this business.
    repeats = len(cfg["recent"])
    return (repeats + 1) / (repeats + 2)


def _select(
    db: competitor._Index,
    rows: list[Row],
    cfg: Document,
    plan: Document,
    rates: list[tuple[float, float, float]],
) -> str | None:
    """Optimize expected terminal coverage, then remaining budget and requests."""
    permit, seen = db.permit, plan["replies"]
    slots = min(permit["queries"], permit["limit"] - plan["initial_size"]) - len(seen)
    budget = min(permit["budget"], permit["expires"] - db.now) - plan["spent"]
    if min(slots, budget) <= 0:
        return None
    pages = sorted(
        p
        for p in permit["available"]
        if p not in seen and p not in db.available and db.catalog[p]["cost"] <= budget
    )
    if len(pages) > 6 or sum(not db.catalog[p]["firm"] for p in pages) > 1:
        raise ValueError("outside the trial planning limits")
    bits = {p: 1 << i for i, p in enumerate(pages)}
    soft = sum(bit for p, bit in bits.items() if not db.catalog[p]["firm"])
    costs = {bit: db.catalog[p]["cost"] for p, bit in bits.items()}
    affordable = {
        mask
        for mask in range(1 << len(bits))
        if mask.bit_count() <= slots and sum(c for b, c in costs.items() if mask & b) <= budget
    }

    # Several rows can require the same document. Conversely one unknown
    # document cannot contain two different named histories. Account for
    # these dependencies before optimizing across all affordable suffixes.
    routes = []
    roles: dict[str, set[Table]] = defaultdict(set)
    conditional = set()
    for row, decision, profile in zip(rows, plan["decisions"], rates, strict=True):
        if not decision["needs"]:
            continue
        case = rival._Roles(db, row)
        route = rival._forecast(case, bits, affordable, profile)
        if route is None:
            continue
        if len(decision.get("paths", [])) > 1:
            conditional.update(case.primary)
        demands = steward._demands(case)
        for page in case.primary:
            roles[page].update(demands)
        routes.append((route, case.primary, demands))

    groups: Counter[rival._Fork] = Counter()
    for route, primary, demands in routes:
        weight = 1.0
        if demands:
            weight = min(weight, sum(1 / len(roles[p]) for p in sorted(primary)))
            if any(t in db.tables for t in demands):
                weight *= 0.25
        outcomes = tuple(
            rival._Outcome(o.pages, weight * o.value, o.probability) for o in route.outcomes
        )
        groups[rival._Fork(route.reveal, outcomes, route.partial)] += 1
    if not groups:
        return None

    # Do not let aggregate page popularity break a tie against a firm
    # identity reveal. Practice preferences apply only after information.
    live = [p for p, bit in bits.items() if any(o.pages & bit for f in groups for o in f.outcomes)]
    kinds = forks.options(plan["packet"], plan)
    classes = {kinds.get(p) for p in live}
    prefer = {r["prefer"] for r in cfg["pairs"] if r["avoid"] in classes} - set(cfg["retired"])

    def priority(p: str) -> tuple:
        bit = bits[p]
        reveal = sum(n for f, n in groups.items() if f.reveal & bit)
        size = sum(n for f, n in groups.items() if any(o.pages & bit for o in f.outcomes))
        return (
            p in conditional and db.catalog[p]["firm"],
            reveal / costs[bit],
            kinds.get(p) in prefer,
            p in db.files,
            size / costs[bit],
        )

    order = [bits[p] for p in sorted(live, key=priority, reverse=True)]
    choice = advocate._buy(groups, affordable, costs, order, soft, _service(cfg))
    return pages[choice.bit_length() - 1] if choice else None


def _table(raw: bytes) -> tuple[list[str], list[Row]]:
    header, *cells = csv.reader(io.StringIO(raw.decode(), newline=""), strict=True)
    if (
        len(header) != len(set(header))
        or len(header) > 64
        or not 0 < len(cells) <= 512
        or len(raw) > 2**20
    ):
        raise ValueError("invalid export")
    return header, [dict(zip(header, row, strict=True)) for row in cells]


_FIELD = re.compile(r'("(?:[^"]|"")*"|[^",\r\n]*)(,|\r\n|\r|\n|\Z)')


def _render(raw: bytes, column: str, decisions: list[Document]) -> bytes:
    """Change only authorized CSV fields, preserving other spellings and separators."""
    header, rows = _table(raw)
    text = raw.decode()
    pieces = []
    start = cursor = 0
    for i in range(len(rows) + 1):
        for j, name in enumerate(header):
            match = _FIELD.match(text, cursor)
            if match is None or (match[2] == ",") != (j + 1 < len(header)):
                raise ValueError("ambiguous CSV")
            if i and name == column and decisions[i - 1]["action"] == "repair":
                desired = decisions[i - 1]["new"]
                pieces.append(text[start:cursor])
                if match[1].startswith('"'):
                    desired = '"' + desired.replace('"', '""') + '"'
                pieces.append(desired)
                start = match.end(1)
            cursor = match.end()
    if cursor != len(text):
        raise ValueError("unrecognized trailing input")
    pieces.append(text[start:])
    return "".join(pieces).encode()


def _check_reader(before: bytes, after: bytes, column: str, decisions: list[Document]) -> None:
    header, rows = _table(before)
    names, actual = _table(after)
    if names != header:
        raise ValueError("changed header")
    for original, result, claim in zip(rows, actual, decisions, strict=True):
        if original[column] != claim["old"] or (claim["action"] == "repair") != (
            claim["old"] != claim["new"]
        ):
            raise ValueError("inconsistent edit")
        if result != original | {column: claim["new"]}:
            raise ValueError("unexpected CSV result")


def _replace(path: Path, before: bytes, after: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(after)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        if path.read_bytes() != before or path.resolve() != path or path.stat().st_nlink != 1:
            raise ValueError("intervening edit")
        os.replace(tmp, path)
        if path.read_bytes() != after:
            raise ValueError("unconfirmed replacement")
    finally:
        tmp.unlink(missing_ok=True)


def _state(target: Path) -> Path:
    home = target.with_name(target.name + ".delivery")
    if target.resolve() != target or target.stat().st_nlink != 1 or home.resolve() != home:
        raise ValueError("expected an isolated local installation")
    home.mkdir(exist_ok=True, mode=0o700)
    pointer = home / "current"
    if not pointer.exists():
        if any(home.iterdir()):
            raise ValueError("missing current receipt")
        with pointer.open("xb") as stream:
            stream.write(bytes_of(None))
    return home


def _lineage(target: Path, pin: Document | None, grant: Document | None = None) -> list[Document]:
    """Trace active edits back from the pinned file to the first receipt."""
    home = _state(target)
    if (home / "current").read_bytes() != bytes_of(pin):
        raise ValueError("wrong active receipt")
    newer = grant
    chain = []
    version = checksum(target.read_bytes())
    while pin is not None:
        txn = pin["txn_id"]
        if len(chain) >= 256 or not re.fullmatch("[0-9a-f]{64}", txn):
            raise ValueError("invalid journal")
        raw = (home / (txn + ".receipt")).read_bytes()
        record = json.loads(raw)
        if (
            checksum(raw) != pin["head"]
            or record["txn_id"] != txn
            or record["target"] != str(target)
            or record["after"] != version
        ):
            raise ValueError("stale snapshot or receipt")
        if newer and (
            newer["edition"] <= record["edition"]
            or newer["as_of"] < record["as_of"]
            or any(newer[k] != record[k] for k in ("root", "reader"))
        ):
            raise ValueError("invalid continuation")
        chain.append(record)
        version, pin, newer = record["source_sha256"], record["previous"], record
    return chain


def _commit(
    target: Path, grant: Document, raw: bytes, after: bytes, report: Document
) -> Document:
    home = _state(target)
    txn = report["digest"]
    fields = ("target", "root", "reader", "as_of", "edition", "previous", "column", "source_sha256")
    record = {k: grant[k] for k in fields}
    edits = [i for i, d in enumerate(report["decisions"]) if d["action"] == "repair"]
    encoded = bytes_of(dict(record, txn_id=txn, after=checksum(after), edits=edits))
    pin = {"txn_id": txn, "head": checksum(encoded)}
    with (home / (txn + ".before")).open("xb") as stream:
        stream.write(raw)
    with (home / (txn + ".receipt")).open("xb") as stream:
        stream.write(encoded)
    _lineage(target, grant["previous"], grant)
    if checksum(target.read_bytes()) != grant["source_sha256"]:
        raise ValueError("stale target")
    # If replacement is interrupted, a receipt/file mismatch stops further
    # writes. The trial assumes exclusive custody and a single writer.
    _replace(home / "current", bytes_of(grant["previous"]), bytes_of(pin))
    _replace(target, raw, after)
    _lineage(target, pin)
    return pin


def undo(target: Path, txn_id: str, head: str) -> Document:
    """Restore the exact preceding CSV only from the still-current receipt."""
    pin = {"txn_id": txn_id, "head": head}
    home = _state(target)
    record = _lineage(target, pin)[0]
    before = (home / (txn_id + ".before")).read_bytes()
    after = target.read_bytes()
    if checksum(before) != record["source_sha256"] or checksum(after) != record["after"]:
        raise ValueError("changed backup or target")
    _replace(target, after, before)
    _replace(home / "current", bytes_of(pin), bytes_of(record["previous"]))
    _lineage(target, record["previous"])
    return dict(pin, status="reverted")


def _assess(
    grant: Document, packet: Document, rows: list[Row], touched: set[int], plan: Document
) -> competitor._Index:
    db = competitor._Index(grant, packet, rows)
    if len({db.identity, db.date, db.column}) != 3:
        raise ValueError("ambiguous objective")
    keys = [row[db.identity] for row in rows]
    if len(set(keys)) != len(keys) or any(not key.strip() for key in keys):
        raise ValueError("ambiguous protected keys")

    paid = {p for p, reply in plan["replies"].items() if reply != "unavailable"}
    if not set(grant["available"]) <= db.catalog.keys():
        raise ValueError("request absent from signed catalog")
    if db.available & db.catalog.keys() != paid:
        raise ValueError("unmetered or unauthenticated material")
    for name, records in db.tables.items():
        for start, end, scope, ref, _, _ in records:
            if db.column in scope or start >= end:
                raise ValueError("invalid temporal source")
            if ref in db.catalog and (
                name == "policy" or not db.catalog[ref]["scope"].items() <= scope.items()
            ):
                raise ValueError("source outside its certified partition")
    for channel, members in db.registers.items():
        if not members.intersection(paid) <= db.required.get(channel, set()):
            raise ValueError("wrong register")
    plan["decisions"] = [_decision(db, row, i in touched) for i, row in enumerate(rows)]
    return db


def _event(db: competitor._Index, decisions: list[Document], seen: Document, page: str) -> Document:
    relevant = []
    for d in decisions:
        paths = [set(d["needs"]).union(p) for p in d.get("paths", [[]])]
        if any(page in path for path in paths):
            relevant.append(paths)
    return {
        "firm": db.catalog[page]["firm"],
        "cost": db.catalog[page]["cost"],
        "size": len(relevant),
        "primary": page in db.files,
        "joint": any(len(path) > 1 for paths in relevant for path in paths),
        "conditional": any(len(paths) > 1 for paths in relevant),
        "after_primary": bool(db.files.intersection(seen)),
        "after_failure": "unavailable" in seen.values(),
    }


def run(
    target: Path,
    grant: Document,
    packet: Document,
    cfg: Document,
    supply: Callable[[object, str], Document | None],
) -> tuple[Document, Document | None]:
    """Deliver one edition under broker custody and return its checked reader and receipt."""
    raw = target.read_bytes()
    authorization = bytes_of(grant)
    if (
        grant["v"] != 2
        or grant["target"] != str(target)
        or grant["as_of"] > grant["expires"]
        or grant["source_sha256"] != checksum(raw)
        or grant["capture_sha256"] != checksum(bytes_of(packet))
        or len(packet["materials"]) > grant["limit"]
    ):
        raise ValueError("wrong, expired or stale inputs")
    _, rows = _table(raw)
    previous = _lineage(target, grant["previous"], grant)
    column = grant["column"]
    touched = {i for r in previous if r["column"] == column for i in r["edits"]}
    replies: Document = {}
    plan: Document = {
        "packet": packet,
        "spent": 0,
        "replies": replies,
        "initial_size": len(packet["materials"]),
    }
    db = _assess(grant, packet, rows, touched, plan)
    initial = {"decisions": plan["decisions"]}
    signals = chains.describe(packet, initial)
    profiles = {}
    rates = []
    for signal in signals:
        key = tuple(sorted(signal.items()))
        if key not in profiles:
            profiles[key] = _rates(signal, cfg)
        rates.append(profiles[key])

    # The broker supplies only the current edition and authorized responses.
    # Never silently reopen a spent or interrupted allowance after a retry.
    slot = checksum(bytes_of([grant["root"], grant["edition"], str(target)]))
    reservation = _state(target) / (slot + ".requests")
    lessons = []
    with reservation.open("xb") as ledger:
        while page := _select(db, rows, cfg, plan, rates):
            event = _event(db, plan["decisions"], replies, page)
            plan["spent"] += event["cost"]
            if (
                page not in grant["available"]
                or page in replies
                or event["cost"] <= 0
                or len(replies) >= grant["queries"]
                or plan["initial_size"] + len(replies) >= grant["limit"]
                or plan["spent"] > grant["budget"]
                or db.now + plan["spent"] > grant["expires"]
                or target.read_bytes() != raw
                or authorization != bytes_of(grant)
            ):
                raise ValueError("unauthorized request")
            ledger.write(bytes_of([page, plan["spent"]]) + b"\n")
            ledger.flush()
            os.fsync(ledger.fileno())
            reply = supply(None, page)
            if reply is None:
                replies[page] = "unavailable"
            else:
                if checksum(bytes_of(reply["body"])) != page:
                    raise ValueError("substituted reply")
                replies[page] = checksum(bytes_of(reply))
                packet["materials"].append(reply)
            earlier = plan["decisions"]
            db = _assess(grant, packet, rows, touched, plan)
            gain = sum(
                a["action"] == "hold" and b["action"] != "hold"
                for a, b in zip(earlier, plan["decisions"], strict=True)
            )
            lessons.append(dict(event, gain=gain, success=reply is not None))

    original = {**packet, "materials": packet["materials"][: plan["initial_size"]]}
    if authorization != bytes_of(grant) or checksum(bytes_of(original)) != grant["capture_sha256"]:
        raise ValueError("changed authority or initial sources")
    report: Document = {
        "decisions": plan["decisions"],
        "queries": list(replies),
        "replies": replies,
        "spent": plan["spent"],
        "native": None,
        "search": {
            "lessons": lessons,
            "chains": chains.observe(initial, plan, signals),
            "service_weight": _service(cfg),
        },
    }
    report["digest"] = checksum(bytes_of([grant, packet, report]))
    after = _render(raw, column, plan["decisions"])
    _check_reader(raw, after, column, plan["decisions"])
    if target.read_bytes() != raw:
        raise ValueError("intervening edit")
    receipt = _commit(target, grant, raw, after, report) if after != raw else None
    _check_reader(raw, target.read_bytes(), column, plan["decisions"])
    return report, receipt
