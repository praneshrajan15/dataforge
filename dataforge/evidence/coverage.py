"""Admission of signed partitions and reconstruction of charged reads."""

from __future__ import annotations

from dataforge.evidence.authority import (
    HEX,
    Capture,
    Record,
    digest,
    fields,
    matches,
    require,
    tick,
    wire,
)
from dataforge.evidence.documents import TOKEN, Index


def check_catalog(
    packet: Record, grant: Record, capture: Capture, header: list[str], facts: Index
) -> None:
    """Only the issuer can bound the possible reach of an unread page."""
    body = packet["charter"]["body"]
    primary = set(body["files"])
    members = [p for _, ids in capture.closures.values() for p in ids]
    catalog = body["catalog"]
    require(
        len(members) == len(set(members)) and not primary.intersection(members),
        "Conflicting page identities.",
    )
    allowed = grant["available"]
    require(
        isinstance(allowed, list)
        and all(matches(p, HEX) for p in allowed)
        and len(allowed) == len(set(allowed))
        and set(allowed) <= catalog.keys(),
        "Invalid inspection grant.",
    )
    require(tick(grant["budget"]) <= 12, "Excessive cost allowance.")
    for ref, item in catalog.items():
        fields(item, "scope cost firm")
        scope = item["scope"]
        require(ref in primary or (ref in members and scope == {}), "Unregistered request.")
        require(0 < tick(item["cost"]) <= 12 and type(item["firm"]) is bool, "Invalid page terms.")
        require(
            isinstance(scope, dict)
            and set(scope) <= set(header) - {grant["column"]}
            and all(matches(value, TOKEN) for value in scope.values()),
            "Invalid certified partition.",
        )
        if ref in capture.documents:
            text = capture.documents[ref]["text"]
            if ref in primary:
                require(
                    not text.startswith(("From ", "Decisions for ")),
                    "All governing notices must be supplied up front.",
                )
            else:
                channel = text.partition("\n")[0].removeprefix("Decisions for ")
                require(
                    channel in capture.closures and ref in capture.closures[channel][1],
                    "Wrong decision channel.",
                )
    for fact in facts.facts:
        if fact.origin in catalog:
            scope = catalog[fact.origin]["scope"]
            require(
                scope.items() <= fact.where.items(), "Source contradicts its certified partition."
            )


def outstanding(body: Record, capture: Capture, row: dict[str, str]) -> list[str]:
    """A blank protected field cannot disprove applicability."""
    return sorted(
        p
        for p in set(body["files"]) - capture.documents.keys()
        if all(not row[k] or row[k] == v for k, v in body["catalog"][p]["scope"].items())
    )


def ledger(packet: Record, grant: Record, attempts: list[Record]) -> tuple[dict[str, str], int]:
    """Charge even a failed read. Verification never opens the reply directory."""
    catalog = packet["charter"]["body"]["catalog"]
    require(
        len(attempts) <= grant["queries"]
        and len(packet["materials"]) + len(attempts) <= grant["limit"],
        "Request limit exceeded.",
    )
    seen: dict[str, str] = {}
    cost = 0
    last = grant["as_of"]
    for entry in attempts:
        fields(entry, "id reply at")
        page = entry["id"]
        require(
            matches(page, HEX)
            and page in grant["available"]
            and page not in seen
            and page in catalog,
            "Repeated or unauthorized request.",
        )
        price = tick(catalog[page]["cost"])
        cost += price
        at = tick(entry["at"])
        require(
            at >= last and at + price <= grant["expires"] and cost <= grant["budget"],
            "Inspection expired or over budget.",
        )
        last = at + price
        reply = entry["reply"]
        if reply is None:
            seen[page] = "unavailable"
        else:
            fields(reply, "body signature")
            require(digest(wire(reply["body"])) == page, "Substituted reply.")
            packet["materials"].append(reply)
            seen[page] = digest(wire(reply))
    return seen, cost
