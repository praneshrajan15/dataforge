"""Independent Python procedure for a maintained dispatch installation."""

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from decimal import Decimal, localcontext
from itertools import combinations

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def bytes_of(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def unpack(signed, issuer):
    message = signed["body"]
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(issuer))
    key.verify(bytes.fromhex(signed["signature"]), bytes_of(message))
    return message


def one(items):
    if len(items) != 1:
        raise LookupError("absent or conflicting")
    return items[0]


class Database:
    def __init__(self, permit, packet):
        self.permit = permit
        book = unpack(packet["charter"], permit["root"])
        for key in ("reader", "column", "edition", "as_of"):
            if book[key] != permit[key]:
                raise ValueError("stale")
        self.now = permit["as_of"]
        self.anchors = book["anchors"]
        first, *clauses = book["text"].splitlines()
        self.identity, self.date = re.fullmatch(
            r"Identify records by (\w+) and date them by (\w+)\.", first
        ).groups()
        self.permissions = {}
        self.required = {}
        for line in clauses:
            if " may issue " in line:
                key, rules = line.split(" may issue ")
                roles, end = rules[:-1].split(" through ")
                if int(end) >= self.now:
                    self.permissions[key] = set(roles.split(", "))
            else:
                channel, through, hashes = re.fullmatch(
                    r"All (\w+) decisions must be registered here\. Through (\d+) we recorded (.+)\.", line
                ).groups()
                if int(through) >= self.now:
                    self.required[channel] = set(hashes.split(", ")) if hashes != "none" else set()
        self.tables = defaultdict(list)
        self.registers = defaultdict(set)
        self.primary = set()
        self.available = set()
        self.column = permit["column"]
        if len(packet["materials"]) > permit["limit"]:
            raise ValueError("budget")
        for signed in packet["materials"]:
            self.insert(signed)
        if self.primary != set(book["files"]):
            raise ValueError("missing source")

    def insert(self, envelope):
        issuer = envelope["body"]["issuer"]
        if issuer not in self.permissions:
            return
        try:
            body = unpack(envelope, issuer)
        except InvalidSignature:
            return
        if body["recorded"] > self.now or any(
            body[k] != self.permit[k] for k in ("edition", "reader", "column")
        ):
            return
        ref = checksum(bytes_of(body))
        if ref in self.available:
            return
        text, name = body["text"], body["name"]
        if text.startswith("Decisions for "):
            if "decisions" not in self.permissions[issuer]:
                return
            caption, text = text.split("\n", 1)
            name = caption.split()[-1]
            self.registers[name].add(ref)
            kind = "decisions"
        else:
            self.primary.add(ref)
            kind = "history"
        self.available.add(ref)
        if text.startswith("From "):
            if "notices" not in self.permissions[issuer]:
                raise ValueError("policy issuer")
            for i, sentence in enumerate(text.splitlines(), 1):
                dates, rest = sentence[:-1].split(" for ", 1)
                start, end = dates.removeprefix("From ").split(" until ")
                predicates, decision = rest.split(", ", 1)
                scope = {} if predicates == "all" else dict(x.split("=") for x in predicates.split(" and "))
                clause, _, choices = decision.partition(" unless ")
                self.tables["policy"].append((int(start), int(end), scope, ref, i, (clause, choices.split(" or ") if choices else [])))
            return
        rows = csv.DictReader(io.StringIO(text))
        headings = rows.fieldnames
        outputs = headings[-1:]
        if headings[-5:] == ["instrument", "lot", "unit", "raw", "rate"]:
            kind, outputs = "readings", headings[-5:]
        elif headings[-7:] == ["instrument", "lot", "unit", "factor", "uncertainty", "tolerance", "places"]:
            kind, outputs = "calibrations", headings[-7:]
        if kind not in self.permissions[issuer]:
            raise ValueError("issuer")
        for i, row in enumerate(rows, 2):
            start, end = int(row.pop("from")), int(row.pop("until"))
            values = {key: row.pop(key) for key in outputs}
            table = (kind, name)
            if kind == "history" and self.column not in values:
                table = ("aliases", outputs[0])
            if kind == "calibrations":
                table = ("scale", values["instrument"], values["lot"], values["unit"])
            self.tables[table].append((start, end, row, ref, i, values))

    def solve(self, row):
        day, col = int(row[self.date]), self.column
        values = {k: v for k, v in row.items() if k != col}
        path, channels, needs = [], [], set()
        evaluating = set()

        def value_of(key):
            if key not in values:
                if key in evaluating:
                    raise LookupError("cycle")
                evaluating.add(key)
                values[key] = one(join(("aliases", key)))[key]
                evaluating.remove(key)
            return values[key]

        def join(table):
            matches = []
            for start, end, predicate, document, line, payload in self.tables.get(table, ()):
                if not start <= day < end:
                    continue
                if any(k in values and values[k] and values[k] != v for k, v in predicate.items()):
                    continue
                if all(value_of(k) == v for k, v in predicate.items()):
                    matches.append(payload)
                    path.append([document, line])
            return matches

        def resolve():
            clause, exceptions = one(join("policy"))
            channels.extend(exceptions)
            for register in channels:
                if register not in self.required or self.registers[register] - self.required[register]:
                    raise LookupError("unsealed")
                needs.update(self.required[register] - self.registers[register])
            if needs:
                raise LookupError("missing")
            overrides = [event for name in exceptions for event in join(("decisions", name))]
            if overrides:
                return one(overrides)[col]
            if clause == f"{col} is optional" and row[col]:
                raise LookupError("existing optional entry")
            if clause == f"leave {col} blank" or (exceptions and clause == f"{col} is optional"):
                return ""
            if re.fullmatch(rf"take {col} from \w+", clause):
                return one(join(("history", clause.split()[-1])))[col]
            measurement = re.fullmatch(rf"calculate {col} in (\w+) from (\w+)", clause)
            if not measurement:
                raise LookupError("unsupported")
            unit, source = measurement.groups()
            sample = one(join(("readings", source)))
            scale = one(join(("scale", sample["instrument"], sample["lot"], unit)))
            if sample["unit"] != unit or Decimal(scale["uncertainty"]) > Decimal(scale["tolerance"]):
                raise LookupError("condition")
            with localcontext() as ctx:
                ctx.prec = 96
                rate, factor = Decimal(sample["rate"]), Decimal(scale["factor"])
                amount = Decimal(sample["raw"]) * rate * factor
                result = f"{amount:.{int(scale['places'])}f}"
                if Decimal(result) != amount or rate <= 0 or factor <= 0:
                    raise LookupError("precision")
                return result

        old = row[col]
        try:
            desired = resolve()
            action = "preserve" if old == desired else "repair"
            if desired != old:
                needed = {"replace" if old else "fill"}
                if not desired:
                    needed.add("clear")
                if needed - set(self.permit["effects"]):
                    raise LookupError("permission")
        except LookupError:
            action, desired = "hold", old
        return dict(key=row[self.identity], action=action, new=desired, citations=path,
                    channels=channels, needs=sorted(needs))


def plan(target, grant, sources):
    permit = json.loads(grant.read_bytes())
    if (permit["source_sha256"] != checksum(target.read_bytes()) or permit["target"] != str(target)
            or permit["expires"] < permit["as_of"] or permit["previous"] is not None):
        raise ValueError("unavailable")
    database = Database(permit, json.loads(sources.read_bytes()))
    rows = list(csv.DictReader(io.StringIO(target.read_text())))
    anchors = [{k: v for k, v in row.items() if k != database.column} for row in rows]
    if checksum(bytes_of(anchors)) != database.anchors:
        raise ValueError("wrong keys")
    if len({row[database.identity] for row in rows}) != len(rows):
        raise ValueError("duplicate key")
    decisions = [database.solve(row) for row in rows]
    costs = [set(item["needs"]) for item in decisions if item["needs"]]
    queries = sorted(set().union(*costs))
    remaining = permit["limit"] - len(json.loads(sources.read_bytes())["materials"])
    ceiling = min(len(queries), permit.get("queries", 0), remaining)
    if len(queries) > 12:
        raise ValueError("trial query bound")
    selections = [group for n in range(ceiling + 1) for group in combinations(queries, n)]
    chosen = max(selections, key=lambda group: (sum(need.issubset(group) for need in costs), -len(group)))
    for fingerprint in chosen:
        path = sources.with_suffix(".replies") / (fingerprint + ".json")
        if path.exists():
            message = json.loads(path.read_bytes())
            if checksum(bytes_of(message["body"])) == fingerprint:
                database.insert(message)
    return dict(decisions=[database.solve(row) for row in rows], queries=list(chosen))
