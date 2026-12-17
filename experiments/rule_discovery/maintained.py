"""Maintained comparator. Infer field bindings, then rebuild via dated SQL projections."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
import unicodedata
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from html.parser import HTMLParser
from itertools import permutations, product
from typing import Any


class _Text(HTMLParser):
    """Extract visible text, preserving block boundaries and skipping executable content."""

    def __init__(self) -> None:
        super().__init__()
        self.pieces: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in {"script", "style", "template"}:
            self.skip += 1
        if tag in {"br", "p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.pieces.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "template"} and self.skip:
            self.skip -= 1
        if tag in {"p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.pieces.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.pieces.append(data)


def _clauses(raw: str):
    parser = _Text()
    parser.feed(raw)
    parser.close()
    for chunk in re.split(r"[.!?;\n]+", " ".join(parser.pieces)):
        chunk = " ".join(chunk.split())
        if chunk:
            yield chunk


def _pattern(phrase: str) -> str:
    return r"(?<!\w)" + re.escape(phrase.casefold()) + r"(?!\w)"


def _expand(sentence: str, glossary: dict[str, str]) -> str:
    lowered = unicodedata.normalize("NFKC", sentence).casefold()
    if not glossary:
        return lowered
    meanings = {k.casefold(): v.casefold() for k, v in glossary.items()}
    pattern = "|".join(_pattern(k) for k in sorted(meanings, key=len, reverse=True))
    return re.sub(pattern, lambda m: meanings[m[0]], lowered)


_ISSUE = re.compile(
    r"\b(?:issu(?:e[ds]?|ance|ing)|invoic(?:ing|ed)|bill(?:ed|ing)|rais(?:ed|ing)|"
    r"created|origination|dispatch(?:ed)?|invoice[ -](?:date|day|time|creation|generation)|"
    r"(?:bill|invoice) (?:is |was |gets )?(?:sent|written|raised|produced|generated)|"
    r"(?:date|day|time) (?:of |on |the )*(?:invoice|bill))\b"
)
_PAYMENT = re.compile(
    r"\b(?:settl(?:e[sd]?|ing|ements?)|paid|pay(?:ment|ments|day)|"
    r"remit(?:tances?|ted)?|clear(?:ing|ed|ance)|collection|"
    r"cash[ -](?:receipt|date|day)|pays?|receipt of (?:funds|money)|"
    r"funds (?:are |were )?(?:arrive|arrived|received|credited|transferred))\b"
)
_COMMAND = re.compile(
    r"\b(?:govern\w*|control\w*|determin\w*|basis|appl(?:y|ies|icable|icability)|"
    r"counts?|decid\w*|decisive|anchor\w*|trigg\w*|driv\w*|"
    r"use[sd]?|choose|chosen|operative|qualif\w*|keyed|cut[ -]?off|threshold|"
    r"prefer\w*|follow\w*|select\w*|dictat\w*|eligib\w*|test\w*|based|"
    r"prevail\w*|rule[sd]?|takes? precedence|attribut\w*|look to|rely on|refer to|"
    r"measure\w*|calculat\w*|compar\w*|benchmark\w*|check\w*|timing)\b"
)
_ROLES = {
    "key": re.compile(r"\b(?:id|identifier|key|reference|serial|number|code)\b"),
    "gross": re.compile(r"\b(?:gross|principal|face|base|before deductions|invoice amount)\b"),
    "reserve": re.compile(
        r"\b(?:reserve\w*|retention|escrow|withheld|hold[ -]?back|retained|provision)\b"
    ),
    "exempt": re.compile(
        r"\b(?:exemp\w*|waiv\w*|except\w*|flag|protected|exclud\w*|relief|dispensation)\b"
    ),
    "issued": _ISSUE,
    "settled": _PAYMENT,
}
_MONTHS = ("january", "february", "march", "april", "may", "june",
           "july", "august", "september", "october", "november", "december")
_DATE = re.compile(
    r"\b(?:(\d{4}-\d\d-\d\d)|(\d{1,2})(?:st|nd|rd|th)?[ -]([a-z]{3,9})[ ,.-]+(\d{4})"
    r"|([a-z]{3,9})[ -](\d{1,2})(?:st|nd|rd|th)?[ ,.-]+(\d{4}))\b"
)


def _dates(text: str):
    for match in _DATE.finditer(text):
        if match[1]:
            yield date.fromisoformat(match[1]).isoformat()
        else:
            for month, name in enumerate(_MONTHS, start=1):
                if name.startswith(match[3] or match[5]):
                    year, day = match[4] or match[7], match[2] or match[6]
                    yield date(int(year), month, int(day)).isoformat()


def _event_terms(text: str, fields: dict[str, str]) -> set[str]:
    """Recognize positive governing events and contrasts such as 'X rather than Y'."""
    positive = re.sub(
        r"\b(?:not|rather than|instead of|ignore|disregard|never|excluding)\b"
        r"(?:\s+(?:use|choose|follow)\b)?.*?(?=,|:|\b(?:but|use|choose|follow)\b|$)",
        "", text,
    )
    if re.search(r"(?:is|are|does|do)\s+not\s+(?:the|apply|count|govern|control|relevant)", text):
        positive = re.sub(r"[^,]*?\b(?:is|are|does|do)\s+not\b[^,]*", "", text)
    # A payment modifying a bill is one event. The noun is its object.
    positive = re.sub(r"\b(?:date|day|time) (?:the )?(?:bill|invoice) (?:was |is )?"
                      r"(?:paid|settled|cleared)\b","payment",positive)
    terms = {role for role in ("issued", "settled") if _ROLES[role].search(positive)}
    for role, name in fields.items():
        if role in {"issued", "settled"} and re.search(_pattern(name), positive):
            terms.add(role)
    return terms


def _caption(fragment: str) -> tuple[str | None, int | None]:
    signals = {role for role, pattern in _ROLES.items() if pattern.search(fragment)}
    if "exempt" in signals and re.search(r"\b(?:flag|indicator|boolean|exempt)\b", fragment):
        signals = {"exempt"}
    if "key" in signals and re.search(r"\b(?:id|identifier|reference|key)\b", fragment):
        signals = {"key"}
    if "reserve" in signals and "exempt" not in signals:
        signals = {"reserve"}
    if signals & {"gross", "reserve"} and not re.search(r"\b(?:day|date)\b", fragment):
        signals -= {"issued", "settled"}
    scale = None
    if re.search(r"\b(?:cents?|pennies|pence|minor units?|hundredths?)\b", fragment):
        scale = 100
    elif re.search(r"\b(?:(?:major |whole |currency )?units?|dollars?|pounds?)\b", fragment):
        scale = 1
    return next(iter(signals)) if len(signals) == 1 else None, scale


def _dictionary(documents, glossary):
    """Collect unambiguous local event references before classifying dated clauses."""
    definitions = defaultdict(set)
    entries = set()
    for doc in documents:
        for fragment in _clauses(doc["text"]):
            line = _expand(fragment, glossary)
            if re.search(r"\b(?:in|for|throughout|within) [^,]+,",line):
                line = line.partition(",")[2].strip()
            meaning = re.search(r"\b([\w-]+) (?:to mean|to stand for|as shorthand for) (.+)",line)
            if meaning:
                line = meaning[1]+" stands for "+meaning[2]
            line = re.sub(r"^(?:in|for|under|within) (?:this|our|the|these) [\w-]+ +","",line)
            by = re.match(r"by (.+?) (?:we|i) mean (.+)",line)
            if by:
                line = by[1]+" denotes "+by[2]
            match = re.fullmatch(
                r"(?:the |our )?([\w-]+(?: [\w-]+){0,2})\s*(?:means|denotes|stands for|"
                r"represents|identifies|designates|names|signifies|is|refers to|=|:)\s+(.+)", line)
            if not match or _COMMAND.search(line):
                continue
            term, meaning = match.groups()
            term = re.sub(r"^(?:label|expression|symbol|term|word|code|shorthand) +","",term)
            term = re.sub(r"^(?:here|locally|there|below|above) ","",term)
            if term in {"it","that","this","there","which","answer","date","basis"}:
                continue
            if _ISSUE.search(term) or _PAYMENT.search(term):
                continue
            # Apply the same modifier and negation rules as the governing clauses.
            terms = _event_terms(meaning, {})
            if len(terms)==1:
                definitions[term].update(terms)
                entries.add(fragment)
    terms = {t:next(iter(events)) for t,events in definitions.items() if len(events)==1}
    return {**terms,**glossary},entries


def _extract(columns, documents, glossary):
    """Build constraints from active publications, preserving exact citation fragments."""
    glossary,definitions = _dictionary(documents,glossary)
    hints = defaultdict(set)
    scales = defaultdict(set)
    dates = set()
    strong_dates = set()
    texts = []
    citations = []
    for doc in sorted(documents, key=lambda d: d["id"]):
        for number, quote in enumerate(_clauses(doc["text"]), 1):
            if quote in definitions:
                citations.append({"id":doc["id"], "clause":number, "text":quote})
                continue
            text = _expand(quote, glossary)
            mentions = [name for name in columns if re.search(_pattern(name), text)]
            days = set(_dates(text))
            dates.update(days)
            if re.search(r"\b(?:effective|starting|beginning|commenc\w*|from|since|as of)\b", text):
                strong_dates.update(days)
            command = bool(_COMMAND.search(text))
            # Recover ordinal correspondence as an ordered relation, not by
            # nearest noun. Preserve the whole caption when it contains a pipe.
            if len(mentions)>1 and re.search(r"\b(?:respectively|in that order)\b", text):
                positions = sorted((m.start(),role) for role in ("issued","settled")
                                   for m in _ROLES[role].finditer(text))
                ordered = sorted(mentions,key=text.index)
                if len(positions)==len(ordered):
                    for (_,role),column in zip(positions,ordered,strict=True):
                        hints[role].add(column)
                citations.append({"id":doc["id"],"clause":number,"text":quote})
                continue
            if not command or re.search(r"\b(?:column|field|holds?|records?|stores?)\b", text):
                for piece in re.split(r",\s*|\s+(?:and|while|whereas)\s+", text):
                    names = [name for name in mentions if re.search(_pattern(name), piece)]
                    if len(names) == 1:
                        role, scale = _caption(re.sub(_pattern(names[0]), "", piece))
                        if role:
                            hints[role].add(names[0])
                        if scale:
                            scales[names[0]].add(scale)
            texts.append((text, mentions, command))
            citations.append({"id": doc["id"], "clause": number, "text": quote})
    event_clauses = []
    factors = set()
    waivers = set()
    for text, mentions, command in texts:
        if mentions and not command:
            continue
        if re.search(r"\b(?:withdrawn|retracted|obsolete|formerly|unrelated)\b", text):
            continue
        if re.search(r"\b(?:illustrative|example|reference only|information only|draft|archived)\b", text):
            continue
        if command or (not mentions and re.search(
                r"\b(?:dates?|days?|times?|on|when|upon|at|trigger|issued|settled|paid|invoiced|"
                r"choice|depend\w*|places?|assign\w*|according to|change|switch|classif\w*|scheme)\b",
                text)):
            event_clauses.append(text)
        if not mentions and _ROLES["reserve"].search(text):
            negative = re.search(r"\b(?:deduct\w*|less|minus|subtract\w*|reduce\w*|withhold|net of)\b", text)
            positive = re.search(r"\b(?:add(?:ed|s|ing)?|plus|increase\w*|supplemented)\b", text)
            if re.search(r"\b(?:do not deduct|no deduction|ignore|without adjustment|unchanged)\b", text):
                if not _ROLES["exempt"].search(text):
                    factors.add(0)
            elif bool(positive) != bool(negative):
                factors.add(1 if positive else -1)
        if not mentions and _ROLES["exempt"].search(text):
            if re.search(r"\b(?:no exemptions?|without exception|even if exempt|including exempt|regardless)\b", text):
                waivers.add(False)
            elif re.search(r"\b(?:except|unless|skip|waived|exclude|retain|unchanged|disregard)\b", text):
                waivers.add(True)
    return hints, scales, strong_dates or dates, event_clauses, factors, waivers, citations


def _valid_date(value: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", value)) and date.fromisoformat(value).isoformat() == value


def _number(value: str) -> bool:
    return bool(re.fullmatch(r"(?:0|[1-9]\d{0,11})", value))


def _layouts(rows, headers, hints, scales):
    """Infer each column by admissible types, ordering, uniqueness and exact conversion."""
    eligible = {}
    for h in headers:
        values = [r[h] for r in rows]
        roles = set()
        if all(values) and len(set(values)) == len(rows):
            roles.add("key")
        if all(_valid_date(v) for v in values):
            roles.update({"issued", "settled"})
        if all(_number(v) for v in values):
            roles.update({"gross", "reserve"})
        if set(values) <= {"0", "1"}:
            roles.add("exempt")
        eligible[h] = roles
    for order in permutations(headers):
        fields = dict(zip(_ROLES, order, strict=True))
        if any(role not in eligible[h] or (hints[role] and h not in hints[role])
               for role, h in fields.items()):
            continue
        if any(r[fields["issued"]] > r[fields["settled"]] for r in rows):
            continue
        for gross, reserve in product((1, 100), repeat=2):
            units = {"gross": gross, "reserve": reserve}
            if any(scales[fields[k]] and amount not in scales[fields[k]]
                   for k, amount in units.items()):
                continue
            if all(int(r[fields[k]]) % scale == 0 for k, scale in units.items() for r in rows):
                yield fields, units


_SCHEMA = """
CREATE TABLE measurements(
    layout INTEGER, business_key TEXT, issued TEXT, settled TEXT,
    gross INTEGER, reserve INTEGER, exempt INTEGER, expected INTEGER,
    PRIMARY KEY(layout, business_key));
CREATE TABLE amendments(
    id INTEGER PRIMARY KEY, layout INTEGER, basis TEXT, effective TEXT,
    factor INTEGER, waiver INTEGER);
CREATE VIEW evaluated AS
  WITH dated AS (
    SELECT id, business_key, expected, gross, reserve, factor, waiver, exempt, effective,
           CASE basis WHEN 'issued' THEN issued ELSE settled END AS assessment_day
    FROM measurements JOIN amendments USING(layout)
  )
  SELECT id, business_key, expected, gross +
      CASE WHEN assessment_day >= effective AND NOT (waiver AND exempt)
           THEN factor * reserve ELSE 0 END AS amount
  FROM dated;
CREATE TEMP TABLE consistent AS SELECT id FROM amendments WHERE 0;
"""


def _build(db, rows, history, layouts, domains):
    db.executescript(_SCHEMA)
    candidates = {}
    for layout, (fields, scales) in enumerate(layouts):
        db.executemany(
            "INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ((layout, r[fields["key"]], r[fields["issued"]], r[fields["settled"]],
              int(r[fields["gross"]]) // scales["gross"],
              int(r[fields["reserve"]]) // scales["reserve"], int(r[fields["exempt"]]),
              int(r["reported"]) if "reported" in r else None) for r in rows + history),
        )
        dates, event_clauses, factors, waivers = domains
        terms = set()
        for clause in event_clauses:
            terms.update(_event_terms(clause, fields))
        for start, event, operation, exception in product(
            dates, sorted(terms or {"issued", "settled"}), factors, waivers
        ):
            ident = len(candidates)
            db.execute("INSERT INTO amendments VALUES (?, ?, ?, ?, ?, ?)",
                       (ident, layout, event, start, operation, exception))
            candidates[ident] = {"fields": fields, "scales": scales, "basis": event,
                                 "effective": start, "factor": operation, "waiver": exception}
    db.execute(
        "INSERT INTO consistent SELECT id FROM evaluated WHERE expected IS NOT NULL "
        "GROUP BY id HAVING count(*)=? AND sum(amount<>expected)=0", (len(history),)
    )
    rules = [candidates[i] for i, in db.execute("SELECT id FROM consistent ORDER BY id")]
    bounds = {k: [lo, hi] for k, lo, hi in db.execute(
        "SELECT business_key,min(amount),max(amount) FROM evaluated JOIN consistent USING(id) "
        "WHERE expected IS NULL GROUP BY business_key ORDER BY business_key"
    )}
    return rules, bounds, len(candidates)


def _witness(rules):
    """Distinguish candidate rules without access to the judge or its answers."""
    days = sorted({date.fromisoformat(rule["effective"]) for rule in rules})
    dates = {day.isoformat() for day in days}
    dates.update((day - timedelta(days=1)).isoformat() for day in days if day > date.min)
    for issue, paid, flag in product(sorted(dates), sorted(dates), (0, 1)):
        if issue > paid:
            continue
        trial = {"issued": issue, "settled": paid, "gross": 10, "reserve": 2, "exempt": flag}
        predictions = {rule["factor"] if trial[rule["basis"]] >= rule["effective"]
                       and not (flag and rule["waiver"]) else 0 for rule in rules}
        if len(predictions) > 1:
            return trial
    return {}


def _choice(menu, budget, now, need, glossary):
    """Select a relevant lawful supplement, re-evaluating after each answer."""
    objectives = {
        "basis": r"basis|date|dating|time|when|day|trigger|calendar|period|timing|event|cut.off|appli|commenc|switch|changeover|transition",
        "effective": r"effective|start|from|date|begin|commence|calendar|period",
        "factor": r"reserve|charge|adjust|deduct|amount|payable|benefit|supplement",
        "waiver": r"waiv|exempt|special|relief|exception|exclude",
        "fields": r"column|field|meaning|register|schema|definit|diction|mapping|legend|unit",
    }
    choices = []
    for item in menu:
        price = item["cost"]
        finish = now + item["delay"]
        if (item["purpose"] != "report" or not 0 <= price <= budget
                or not now <= finish < item["until"]):
            continue
        label = _expand(item["title"], glossary)
        if re.search(r"\b(?:draft|retracted|obsolete|advert|marketing|unauthorized|unrelated)\b", label):
            continue
        relevant = sum(bool(re.search(objectives[k], label)) for k in need)
        authority = bool(re.search(r"amend|ruling|policy|circular|official|guidance|clarif|terms|addend"
                                   r"|notice|directive|annex|determination|instruction|contract|revis|update|supplement|variation|change", label))
        if relevant or authority:
            choices.append((-(3*relevant+int(authority)), price, finish, item["id"]))
    return min(choices)[-1] if choices else None


def infer(
    rows: list[dict[str, str]],
    history: list[dict[str, str]],
    documents: list[dict[str, str]],
    menu: list[dict[str, Any]],
    budget: int,
    now: int,
    glossary: dict[str, str],
) -> dict[str, Any]:
    """Rebuild all consistent dated projections, holding on unsupported bindings."""
    if not rows or len(history) < 6:
        return {"hold": "insufficient historical cases"}
    columns = sorted(rows[0])
    if (len(columns) != 6 or "reported" in columns or any(set(r) != set(columns) for r in rows)
            or any(set(r) != set(columns) | {"reported"} for r in history)):
        return {"hold": "invalid column set"}
    try:
        hints, scales, dates, event_clauses, factors, waivers, refs = _extract(columns, documents, glossary)
        layouts = list(_layouts(history+rows, columns, hints, scales))
    except (ValueError, TypeError):
        return {"hold": "invalid date or measurement"}
    if not layouts or not dates:
        missing = set()
        if not layouts:
            missing.add("fields")
        if not dates:
            missing.add("effective")
        question = _choice(menu, budget, now, missing, glossary)
        if question:
            return {"ask": question}
        return {"hold": "missing " + ", ".join(sorted(missing))}
    domain = (sorted(dates), event_clauses,
              sorted(factors or {-1, 0, 1}), sorted(waivers or {False, True}))
    if any(not re.fullmatch(r"-?(?:0|[1-9]\d{0,12})", r["reported"]) for r in history):
        return {"hold": "bad historical currency"}
    with closing(sqlite3.connect(":memory:")) as db:
        rules, bounds, tried = _build(db, rows, history, layouts, domain)
    if not rules:
        return {"hold": "no consistent historical expression"}
    missing = {
        key for key in ("effective", "factor", "basis", "waiver")
        if len({r[key] for r in rules}) > 1
    }
    if any((r["fields"], r["scales"]) != (rules[0]["fields"], rules[0]["scales"]) for r in rules):
        missing.add("fields")
    witness = _witness(rules)
    if missing and (witness or "fields" in missing):
        question = _choice(menu, budget, now, missing, glossary)
        if question:
            return {"ask": question}
    if "fields" in missing:
        return {"hold": "ambiguous field binding or currency scale"}
    if not witness and len(rules) > 1:
        # With zero adjustment, date and exception branches have identical denotation.
        rules = rules[:1]
        missing.clear()
    return {
        "rules": rules,
        "values": bounds,
        "citations": sorted({s["id"] for s in refs}),
        "missing": ", ".join(sorted(missing)),
        "witness": witness,
        "proof": {
            "fragments": refs,
            "layouts": len(layouts),
            "expressions": tried,
            "tested_rows": len(history),
            "unit": "whole",
            "method": "relational division",
            "historical_keys": sorted(r[rules[0]["fields"]["key"]] for r in history),
        },
    }


def main() -> None:
    """Poll independent obligations and rebuild from durable observations after restarts."""
    from ports import Installation

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["activate", "follow", "status"])
    parser.add_argument("workspace")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    installation = Installation(args.workspace)
    if args.action == "activate":
        installation.activate()
        return
    if args.action == "status":
        print(json.dumps(installation.status(), sort_keys=True))
        return
    deferred: dict[int, str] = {}
    while True:
        installation.reconcile()
        for rev in sorted(installation.pending(), reverse=True):
            try:
                proposal = infer(*installation.materials(rev))
                if "ask" in proposal:
                    installation.request(rev, proposal["ask"])
                elif "hold" in proposal:
                    installation.hold(rev, proposal["hold"])
                else:
                    installation.submit(rev, proposal)
                deferred.pop(rev, None)
            except ValueError as exc:
                if deferred.get(rev) != str(exc):
                    print(json.dumps({"revision": rev, "deferred": str(exc)}), flush=True)
                deferred[rev] = str(exc)
        if args.once:
            return
        time.sleep(0.12 if deferred else 0.05)


if __name__ == "__main__":
    main()
