"""Evidence from bounded financial notices. Text never grants permission or runs code."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from typing import Any

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATE = re.compile(
    rf"\b(?:\d{{4}}-\d\d-\d\d|(?:{_DAY}\s+(?:of\s+)?{_MONTH}|{_MONTH}\s+{_DAY}),?\s+\d{{4}})\b"
)
_ISSUE = (
    r"issu(?:e|ed|ing|ance)|billing|billed|raised|dispatch(?:ed)?|invoiced|origination|"
    r"sent|creation|created|generated|bill(?:ing)? (?:day|date)|invoice day"
)
_PAYMENT = (
    r"settle(?:s|d|ment)?|paid|pay(?:ment|s)|remit(?:ted|tance)?|clear(?:s|ed|ance|ing)|cash|"
    r"receipt|received|(?:funds|money) (?:arrive[ds]?|reach(?:es|ed)?|land[sed]*)"
)
_ANCHOR = re.compile(
    r"\b(?:appl(?:y|ies|icable|icability)|affect\w*|anchor\w*|bas(?:ed|is)|boundar\w*|by|"
    r"count\w*|control\w*|criteri\w*|cut.?off|date of record|decid\w*|decis\w*|"
    r"determin\w*|dictat\w*|driv\w*|effect\w*|eligib\w*|fall\w*|follow\w*|from|"
    r"depend\w*|attribut\w*|decis\w*|place[sd]?|as of|on or (?:after|before)|"
    r"refer to|consult|look (?:at|to)|treat\w*|adopt\w*|assign\w*|mark\w*|"
    r"provisions?|revis\w*|cover\w*|determin\w*|consider\w*|turn\w*|judge\w*|"
    r"includ\w*|choose\w*|count\w*|rely|policy|assess\w*|schedule|terms?|method\w*|"
    r"scheme|procedure|implement\w*|point of|entry into|criterion|distinguish\w*|"
    r"order\w*|go(?:es)? (?:on|by)|fall\w*|depend\w*|convention|arrangement|"
    r"according to|bas(?:e|es|ing)|select\w*|choose|choice|compar\w*|check\w*|"
    r"change(?:over)?|transition|revision|admi(?:t|ss)\w*|categor\w*|classif\w*|"
    r"govern\w*|hinge\w*|keyed|operative|period|prevail\w*|qualif\w*|recogn\w*|"
    r"reference date|rel(?:y|ies)|relevant|rule|since|start\w*|tak\w*|timing|"
    r"trigger\w*|us(?:e|ing|ed)|when|which date|turns on|go by|rather than|instead of|"
    r"replaces?|supersedes?|prevails?|based upon|as of|test|choose|matters?|decisive)\b"
)
_CLOCK = re.compile(
    rf"\b(?P<issued>{_ISSUE}|invoice date|date of (?:the )?invoice)\b|"
    rf"\b(?P<settled>{_PAYMENT})\b"
)
_HOLDBACK = r"reserv\w*|hold.?back\w*|retain(?:ed|age|er)?|retention\w*|withh[oe]ld\w*|escrow"
_MONEY = r"gross|face|nominal|principal|amount|sum|price|base (?:amount|value)"
_WAIVER = r"exempt\w*|waiv\w*|exception\w*|exclu\w*|relief|immunity"
_CENTS = r"cents?|minor (?:currency )?units?|pennies|hundredths?"
_UNITS = r"(?:whole|major|full|currency) (?:currency )?units?|dollars?|pounds?|euros?"
_HINTS = {
    "key": r"identifier|reference|number|key|code|id|serial|ref",
    "issued": _ISSUE + r"|invoice date|date of (?:the )?invoice",
    "settled": _PAYMENT,
    "exempt": _WAIVER + r"|flag|indicator",
}
_MONEY_ROLES = ("gross", "reserve")


class _Text(HTMLParser):
    """Read visible phrases from plain text or HTML without retrieving resources."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template", "head"}:
            self.hidden += 1
        elif tag in {"br", "div", "p", "li", "tr", "section", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "template", "head"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in {"div", "p", "li", "tr", "section", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def _has(pattern: str, line: str) -> bool:
    return bool(re.search(rf"\b(?:{pattern})\b", line))


def _date(token: str) -> str:
    if "-" in token:
        return date.fromisoformat(token).isoformat()
    day, year = map(int, re.findall(r"\d+", token))
    month = next(i for i, name in enumerate(_MONTHS, 1) if name in token)
    return date(year, month, day).isoformat()


def _basis(line: str) -> set[str]:
    """Separate a timing instruction from a field caption or an incidental date mention."""
    if _has(
        r"for (?:reference|information) only|illustrative|example|unrelated|"
        r"superseded example|historical note|draft|obsolete|retired",
        line,
    ):
        return set()
    if not (
        _ANCHOR.search(line)
        or _DATE.search(line)
        or _has(
            r"(?:if|by|against|on|under|at|from|with) (?:the |each |its )?"
            r"(?:invoice|date|day|payment|issued|settled|settlement|event)",
            line,
        )
    ):
        return set()
    choices: set[str] = set()
    for m in _CLOCK.finditer(line):
        role = "issued" if m["issued"] else "settled"
        before = line[: m.start()]
        after = line[m.end() :]
        if re.search(
            r"\b(?:not|never|ignore|ignoring|disregard|rather than|instead of|regardless of|except|"
            r"supersedes?|replaces?)\s+"
            r"(?:(?:the|a|date|day|of|invoice|on|at|when|it|was|is|by|that)\s+)*$",
            before,
        ) or re.match(
            r"\s+(?:date\s+)?(?:(?:is|does|must|shall|should)\s+)?"
            r"(?:not\b|never\b|irrelevant\b|ignored\b|(?:replaced|superseded) by\b)",
            after,
        ):
            role = "issued" if role == "settled" else "settled"
        choices.add(role)
    return choices


def _role(phrase: str) -> str | None:
    roles = {r for r, pattern in _HINTS.items() if _has(pattern, phrase)}
    if "exempt" in roles:
        return "exempt"
    if _has(r"gross|face|before|prior to", phrase) and _has(_MONEY, phrase):
        return "gross"
    if _has(_HOLDBACK, phrase):
        return "reserve"
    if _has(r"unique|distinct|identifier", phrase) and not _has(_MONEY, phrase):
        return "key"
    if "key" in roles and not _has(r"amount|sum", phrase):
        return "key"
    if _has(_MONEY, phrase) and not _has(r"date|day|time|when", phrase):
        return "gross"
    if len(roles) == 1:
        return next(iter(roles))
    return None


def _scale(phrase: str) -> int | None:
    minor, whole = _has(_CENTS, phrase), _has(_UNITS, phrase)
    if minor == whole:
        return None
    return 100 if minor else 1


@dataclass
class Evidence:
    """Statements extracted from distinct, previously authenticated editions."""

    dates: set[str] = field(default_factory=set)
    clocks: set[str] = field(default_factory=set)
    factors: set[int] = field(default_factory=set)
    waivers: set[bool] = field(default_factory=set)
    headers: dict[str, set[str]] = field(default_factory=dict)
    scales: dict[str, set[int]] = field(default_factory=dict)
    fragments: list[dict[str, Any]] = field(default_factory=list)


def _policy(ev: Evidence, phrase: str) -> list[str]:
    tags = []
    for token in _DATE.findall(phrase):
        ev.dates.add(_date(token))
        tags.append("effective")
    clocks = _basis(phrase)
    if clocks:
        ev.clocks.update(clocks)
        tags.append("basis")
    minus = _has(r"deduct\w*|subtract\w*|minus|reduce\w*|less|net of|withhold|take off", phrase)
    plus = _has(r"add(?:ed|ition|itional|ing|s)?|plus|increase\w*|supplement\w*", phrase)
    # An exception or a negated operation is not a direction for the whole population.
    if (minus or plus) and not _has(r"not|no|never|without", phrase):
        ev.factors.update(sign for sign, applies in ((-1, minus), (1, plus)) if applies)
        tags.append("adjustment")
    if _has(_WAIVER, phrase):
        if _has(
            r"even if|even when|ignored|regardless|no exemptions?|no exceptions?|including exempt",
            phrase,
        ):
            ev.waivers.add(False)
            tags.append("waiver")
        elif _has(
            r"except|unless|unchanged|skip\w*|excluded|retain|keep\w*|bypass\w*|do not", phrase
        ):
            ev.waivers.add(True)
            tags.append("waiver")
    return tags


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _learn(phrase: str, columns: dict[str, str]) -> tuple[str, str] | None:
    """Ground a local shorthand in an explicit definition from an admitted fragment."""
    term = r"""["'\u201c\u2018]?([\w-]{2,30}(?:\s+[\w-]{1,30}){0,2})["'\u201d\u2019]?"""
    # Discourse prefixes belong to the document, never to the term itself.
    phrase = re.sub(r"^(?:in|for|within|under|throughout) [^,]{1,60},\s*", "", phrase)
    phrase = re.sub(
        r"^(?:the |our )?(?:expression|label|shorthand|term|notation|code|word|symbol) +",
        "",
        phrase,
    )
    phrase = (
        re.sub(
            r"^(?:we )?(?:use|write|read|take) (.+?) (?:to mean|for|as) (.+)$",
            r"\1 denotes \2",
            phrase,
        )
        if "to mean" in phrase
        else phrase
    )
    phrase = re.sub(r"^by (.+?) (?:we|i) mean ", r"\1 means ", phrase)
    phrase = re.sub(r"^(?:in|for|within|under) (?:the|our|these|this) [\w-]+ +", "", phrase)
    forward = re.fullmatch(
        rf"(?:the |our )?{term}(?:\s+(?:means|denotes|represents|stands for|refers to|identifies|names|signifies|designates|is)\s+|\s*[:=]\s*)(.+)",
        phrase,
    )
    reverse = re.fullmatch(
        rf"(.+?)\s+(?:called|known as|labelled|labeled|referred to as)\s+{term}\.?", phrase
    )
    if reverse:
        definition, key = reverse.groups()
    elif forward:
        key, definition = forward.groups()
    else:
        return None
    # A restrictive adjective inside a noun group does not select an event.
    predicate = re.sub(
        r"\b(?:the|each|a) (?:relevant|applicable|operative) (?=\w+)", "", definition
    )
    # Introductory language is not part of a local label. A bounded bare
    # identifier in the naming phrase has priority over its surrounding nouns.
    words = key.split()
    if len(words) > 1 and (
        words[0] in {"here", "in", "under", "our", "this", "for", "within"}
        or re.search(r"\d", words[-1])
    ):
        key = words[-1]
    if (
        key in columns
        or key in {"it", "answer", "this", "there", "that", "date", "which"}
        or _role(key)
        or _ANCHOR.search(key)
        or _has(
            r"apply|applies|decid\w*|govern\w*|control\w*|prevail\w*|supersed\w*|"
            r"chang\w*|in force|to use|takes effect|revis\w*|determin\w*",
            predicate,
        )
        or _DATE.search(phrase)
    ):
        return None
    role = _role(definition)
    if role:
        return key, role
    return None


def _vocabulary(terms: dict[str, str]) -> re.Pattern[str] | None:
    if not terms:
        return None
    ordered = sorted(terms, key=lambda k: (-len(k), k))
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, ordered)) + r")(?!\w)")


def parse(
    documents: list[dict[str, str]], headers: list[str], glossary: dict[str, str]
) -> Evidence:
    """Locate field captions and operative clauses without using source names as labels."""
    ev = Evidence()
    columns = {_normalize(h): h for h in headers}
    if len(columns) != len(headers) or not all(columns):
        raise ValueError("ambiguous column identity")
    if len(glossary) > 100 or len(documents) > 64:
        raise ValueError("document limit")
    aliases = {_normalize(k): _normalize(v) for k, v in glossary.items()}
    if not set(aliases).isdisjoint(columns) or any(
        not k or len(k) > 128 or len(v) > 256 for k, v in aliases.items()
    ):
        raise ValueError("glossary cannot bind columns")
    provided = _vocabulary(aliases)
    field_name = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, columns)) + r")(?!\w)")
    seen: set[str] = set()
    definitions: dict[str, set[str]] = {}
    sources = []
    for item in documents:
        if len(item["text"]) > 65536:
            raise ValueError("fragment limit")
        parser = _Text()
        parser.feed(item["text"])
        parser.close()
        for n, raw in enumerate(re.split(r"[;\n]+|(?<=\.)\s+", " ".join(parser.parts)), 1):
            phrase = _normalize(raw)
            if not phrase or phrase in seen:
                continue
            seen.add(phrase)
            if provided:
                phrase = provided.sub(lambda m: aliases[m.group()], phrase)
            definition = None if field_name.search(phrase) else _learn(phrase, columns)
            if definition:
                key, meaning = definition
                definitions.setdefault(key, set()).add(meaning)
                ev.fragments.append(
                    {
                        "id": item["id"],
                        "fragment": n,
                        "text": raw.strip(),
                        "supports": [f"vocabulary:{key}"],
                    }
                )
            else:
                sources.append((item["id"], n, raw, phrase))

    # Identify parallel dictionary entries from contrasting examples. An
    # unknown local symbol can occupy the same slot in two otherwise equivalent
    # statements whose referents differ. Avoid treating a policy as a definition.
    pairs: dict[str, list[tuple[str, int, str, str, str]]] = {}
    for identity, n, raw, phrase in sources:
        if field_name.search(phrase) or _DATE.search(phrase) or _ANCHOR.search(phrase):
            continue
        events = {m.lastgroup for m in _CLOCK.finditer(phrase) if m.lastgroup}
        symbols = re.findall(r"\b(?=\w*[a-z])(?=\w*\d)\w{3,32}\b", phrase)
        if len(events) != 1 or len(symbols) != 1:
            continue
        key = symbols[0]
        template = _CLOCK.sub("#", phrase.replace(key, "@"))
        pairs.setdefault(template, []).append((identity, n, raw, key, next(iter(events))))
    for group in pairs.values():
        if (
            len({symbol for *_, symbol, _event in group}) != len(group)
            or len({r[-1] for r in group}) != 2
        ):
            continue
        for identity, n, raw, symbol, event in group:
            definitions.setdefault(symbol, set()).add(event)
            ev.fragments.append(
                {
                    "id": identity,
                    "fragment": n,
                    "text": raw.strip(),
                    "supports": [f"parallel definition:{symbol}"],
                }
            )
    # Conflicting local definitions stay unbound. Resolve single meanings independent of order.
    if len(definitions) > 256:
        raise ValueError("vocabulary limit")
    local = {k: next(iter(v)) for k, v in definitions.items() if len(v) == 1}
    vocab = _vocabulary(local)
    pending_references = []
    for identity, n, raw, phrase in sources:
        if vocab:
            phrase = vocab.sub(lambda m: local[m.group()], phrase)
        tags = []
        if field_name.search(phrase):
            # Coordinated captions name both events before either physical field.
            names = field_name.findall(phrase)
            if len(names) > 1 and _has(r"respectively|in that order", phrase):
                events_in_order = [
                    m.lastgroup for m in _CLOCK.finditer(field_name.sub(" ", phrase)) if m.lastgroup
                ]
                if len(events_in_order) == len(names) and set(events_in_order) == {
                    "issued",
                    "settled",
                }:
                    for label, event in zip(names, events_in_order, strict=True):
                        ev.headers.setdefault(columns[label], set()).add(event)
                        tags.append(f"field:{event}")
                ev.fragments.append(
                    {
                        "id": identity,
                        "fragment": n,
                        "text": raw.strip(),
                        "supports": tags or ["coordinated caption"],
                    }
                )
                continue
            segments = re.split(r"\s*[,|]\s*|\s+and\s+", phrase)
            if len(field_name.findall(phrase)) == 1:
                segments = [phrase]
            for segment in segments:
                named = field_name.findall(segment)
                if len(named) != 1:
                    continue
                header = columns[named[0]]
                caption = field_name.sub(" ", segment)
                role = _role(caption)
                if role:
                    ev.headers.setdefault(header, set()).add(role)
                    tags.append(f"field:{role}")
                unit = _scale(caption)
                if unit and role in (*_MONEY_ROLES, None):
                    ev.scales.setdefault(header, set()).add(unit)
                    tags.append(f"scale:{header}")
            if _DATE.search(phrase) or _has(
                r"control\w*|govern\w*|decid\w*|trigger\w*|basis|cutoff", phrase
            ):
                tags.extend(_policy(ev, phrase))
                if not _CLOCK.search(phrase) and len(field_name.findall(phrase)) == 1:
                    pending_references.append((identity, n, raw, phrase))
        else:
            tags.extend(_policy(ev, phrase))
            unit = _scale(phrase)
            if unit:
                role = _role(phrase)
                targets = (role,) if role in _MONEY_ROLES else _MONEY_ROLES
                for target in targets:
                    ev.scales.setdefault(target, set()).add(unit)
                    tags.append(f"scale:{target}")
        if tags:
            ev.fragments.append(
                {"id": identity, "fragment": n, "text": raw.strip(), "supports": sorted(set(tags))}
            )
    for identity, n, raw, phrase in pending_references:
        name = columns[field_name.findall(phrase)[0]]
        roles = ev.headers.get(name, set())
        if len(roles) == 1 and roles <= {"issued", "settled"}:
            expanded = field_name.sub(next(iter(roles)), phrase)
            ev.clocks.update(_basis(expanded))
            ev.fragments.append(
                {
                    "id": identity,
                    "fragment": n,
                    "text": raw.strip(),
                    "supports": ["basis", f"reference:{name}"],
                }
            )
    return ev
