"""Recipient side of the optional signed primary register contract."""

from __future__ import annotations

import re
from itertools import product
from typing import Any

from ..ports import digest, read, require, wire
from .admission import _inventory, _scope


def verify_directory(item: dict[str, Any], grant: dict[str, Any]) -> dict[str, Any]:
    """Every designated issuer signs its entire current inventory, including withdrawals."""
    keys = grant["registers"]
    issuers = {grant["registrar"]} | {p for names in grant["powers"].values() for p in names}
    require(
        set(keys) == issuers == set(item["seals"])
        and len(set(keys.values())) == len(keys)
        and grant["publisher"] not in keys.values(),
        "incomplete issuer inventory",
    )
    for paper in item["instruments"]:
        require(not paper["id"].startswith("book_"), "reserved citation")
    records = {}
    for issuer in sorted(keys):
        part = read(item["seals"][issuer], keys[issuer])
        index = part["index"]
        # The seal binds this calendar entry, including baseline examples and the original return.
        require(
            wire(part)
            == wire(
                {
                    "issuer": issuer,
                    "index": index,
                    "closed": True,
                    "event": digest({k: v for k, v in item.items() if k != "seals"}),
                }
            ),
            "wrong issuer edition",
        )
        for entry in index:
            name = entry["id"]
            require(
                re.fullmatch(r"book_[A-Za-z0-9]{1,24}", name)
                and name not in records
                and set(entry)
                == {
                    "id",
                    "policy",
                    "basis",
                    "recipient",
                    "month",
                    "headers",
                    "where",
                    "origin",
                    "state",
                    "complete",
                    "issued",
                    "expires",
                    "commit",
                    "optional",
                }
                and type(entry["month"]) is int
                and type(entry["issued"]) is int
                and type(entry["expires"]) is int
                and type(entry["optional"]) is bool
                and type(entry["complete"]) is bool
                and entry["state"] in ("current", "withdrawn", "advisory"),
                "invalid directory",
            )
            records[name] = dict(entry, issuer=issuer)
    require(len(records) <= 48, "directory limit")
    return records


def scope(entries: dict[str, Any], party: str, month: int) -> dict[str, Any]:
    """Return the candidate inventory for only the current recipient and period."""
    return {k: d for k, d in entries.items() if (d["recipient"], d["month"]) == (party, month)}


def prepare(x: dict[str, Any], entries: dict[str, Any], raw: str) -> dict[str, Any]:
    """Keep unqualified candidates visible for inspection, but never grant their reads."""
    units, parents, cases, _, _ = _inventory(x)
    rule, _ = _scope(x, cases)
    x.update(directory=entries, acquired={}, bindings={}, source=raw)
    used: set[Any] = set()
    allowed = {}
    require(all(not o["id"].startswith("book_") for o in x["menu"]), "reserved read")
    for name, d in entries.items():
        if (
            d["state"] != "current"
            or not d["complete"]
            or d["origin"] is not None
            or d["basis"] != raw
            or not d["issued"] <= x["asof"]
            or d["expires"] <= x["asof"] + x["decision_due"]
        ):
            continue
        cols = d["headers"]
        if d["issuer"] == x["registrar"] and d["policy"] is None:
            if d["where"][0] == "venue":
                _, sites = d["where"]
                require(
                    sorted(cols) == ["folio", "previous", "reference", "serial"]
                    and isinstance(sites, list)
                    and len(sites) == len(set(sites))
                    and set(sites) <= {r[1] for r in units},
                    "invalid station book",
                )
                covered = {r[0] for r in units if r[1] in sites}
                kind = "journal"
            else:
                require(
                    sorted(cols) in (["previous", "serial"], ["origin", "ticket"]),
                    "register layout",
                )
                axis, lo, hi = d["where"]
                require(
                    axis == "began" and type(lo) is type(hi) is int and lo <= hi, "incomplete slice"
                )
                covered = {u for u, _, a, _, _ in units if lo <= a <= hi}
                kind = "transfer"
        elif d["issuer"] in x["powers"][x["recipient"]] and d["policy"] in rule["citations"]:
            (policy,) = [p for p in x["papers"] if p["id"] == d["policy"]]
            if (
                policy["issuer"] != d["issuer"]
                or policy["at"] > d["issued"]
                or not policy["text"].endswith(" where decided by opening and presence.")
            ):
                continue
            require(
                sorted(cols) in (["counted", "opened", "present"], ["admit", "closing", "entry"]),
                "finding layout",
            )
            axis, value = d["where"]
            require(
                axis in ("opened", "present") and type(value) is int and value in (0, 1),
                "invalid finding domain",
            )
            covered = {
                (a, b) for a, b in product(range(2), repeat=2) if (a, b)[axis == "present"] == value
            }
            kind = "finding"
        else:
            continue
        require(not used.intersection(covered), "overlapping primary claims")
        used.update(covered)
        if covered:
            allowed[name] = (kind, covered, {p for p, _, _ in parents})
    require(
        len(allowed) <= 4 and sum(entries[k]["optional"] for k in allowed) <= 2, "register limit"
    )
    return allowed


def join_journal(parts: list[Any], covered: set[Any], parents: set[Any]) -> dict[str, Any]:
    """Reconcile both halves by receipt identity. A missing row cannot establish absence."""
    units = {}
    departures = {}
    seen = set()
    for labels, *rows in parts:
        schema = tuple(sorted(labels))
        require(
            schema in (("reference", "serial"), ("folio", "previous"))
            and schema not in seen
            and len(rows) <= len(covered),
            "ambiguous journal",
        )
        seen.add(schema)
        for cells in rows:
            row = dict(zip(labels, cells, strict=True))
            if "serial" in row:
                u = row["serial"]
                require(u in covered and u not in units, "duplicate or foreign registration")
                token = units[u] = row["reference"]
                require(token is None or (type(token) is str and token), "invalid registration")
            else:
                token = row["folio"]
                require(
                    type(token) is str
                    and token
                    and token not in departures
                    and row["previous"] in parents,
                    "invalid departure",
                )
                departures[token] = row["previous"]
    references = [v for v in units.values() if v is not None]
    require(
        len(seen) == 2
        and units.keys() == covered
        and len(references) == len(set(references))
        and set(references) == departures.keys()
        and len(set(departures.values())) == len(departures),
        "incomplete journal",
    )
    return {u: departures.get(ref) for u, ref in units.items()}


def apply(
    x: dict[str, Any], name: str, payload: dict[str, Any] | None, allowed: dict[str, Any]
) -> None:
    """Open one salted commitment. A missing read proves nothing, a closed empty slice can."""
    kind, covered, parents = allowed[name]
    entry = x["directory"][name]
    require(
        name not in x["acquired"] and x["budget"] >= 1 and x["now"] < x["decision_due"],
        "unauthorized register read",
    )
    x["now"] += 1
    x["budget"] -= 1
    if payload is None:
        require(entry["optional"], "required register unavailable")
        x["acquired"][name] = {"status": "unavailable"}
        return
    require(
        digest(payload) == entry["commit"]
        and set(payload) == {"grid", "salt"}
        and re.fullmatch("[a-f0-9]{32}", payload["salt"]),
        "substituted extract",
    )
    columns, *records = payload["grid"]
    require(columns == entry["headers"], "wrong extract")
    x["acquired"][name] = {
        "status": "verified",
        "commit": entry["commit"],
        "issuer": entry["issuer"],
        "where": entry["where"],
        "covered": sorted(covered),
    }
    if kind == "journal":
        x["bindings"].update(join_journal(records, covered, parents))
        return
    require(len(records) <= len(covered), "too many rows")
    rows = [dict(zip(columns, row, strict=True)) for row in records]
    if kind == "transfer":
        links = {}
        for row in rows:
            unit = row.get("serial", row.get("ticket"))
            predecessor = row.get("previous", row.get("origin"))
            require(
                unit in covered and unit not in links and predecessor in parents,
                "unscoped transfer",
            )
            links[unit] = predecessor
        require(len(set(links.values())) == len(links), "repeated predecessor")
        x["bindings"].update({u: links.get(u) for u in covered})
    else:
        found: set[tuple[Any, Any]] = set()
        for row in rows:
            a, b, c = (
                row.get(k, row.get(j))
                for k, j in (("opened", "entry"), ("present", "closing"), ("counted", "admit"))
            )
            require(
                all(type(t) is int and t in (0, 1) for t in (a, b, c))
                and (a, b) in covered - found,
                "unscoped ruling",
            )
            found.add((a, b))
            text = f"Finding under {entry['policy']}: opened {a} present {b} counted {c}."
            x["papers"].append(
                {
                    "id": f"{name}_{a}{b}",
                    "issuer": entry["issuer"],
                    "at": entry["issued"],
                    "text": text,
                }
            )
        require(found == covered, "missing ruling")
        # Issuance order is independent of acquisition order, including replacements.
        x["papers"].sort(key=lambda p: (p["at"], p["id"] if p["id"].startswith("book_") else ""))
