"""Read-only investigation and isolated staging. Never infer reader authority from a link."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal, overload

from ..stage import digest
from .catalog import (
    authorize,
    encode,
    materials,
    observations,
    require,
    specification,
    unpack,
)
from .language import Program
from .proof import counterexample, prove
from .surfaces import (
    book_input,
    book_result,
    csv_input,
    csv_result,
    sql_input,
    sql_result,
)

Json = dict[str, Any]
Fields = dict[str, str]
Catalog = dict[str, Json]
Strategy = Callable[[str, int, bool], tuple[Program, int]]


@overload
def investigate(
    grant: Json,
    release: Json,
    records: Catalog,
    strategy: Strategy | None = None,
    render: Literal[False] = False,
) -> Json: ...
@overload
def investigate(
    grant: Json,
    release: Json,
    records: Catalog,
    strategy: Strategy | None = None,
    *,
    render: Literal[True],
) -> tuple[Json, Fields]: ...
def investigate(
    grant: Json,
    release: Json,
    records: Catalog,
    strategy: Strategy | None = None,
    render: bool = False,
) -> Json | tuple[Json, Fields]:
    day = release["day"]
    info = release["content"]
    policy = specification(grant, day, info["definition"])
    require(info["state"] == "open", "release withheld by publisher")
    docs = materials(records, release)
    rows, scale, sources, events = observations(docs, day, grant["population"])
    pending = "pending" in sources[1]["used"].split("_")
    dependencies, issued = {}, None
    layout: Json
    rights = {"read", "retain", "calculate", "publish", "edit"}
    if len(grant["readers"]) > 1:
        rights.add("link")
    for reader in grant["readers"]:
        raw = docs["report", reader]
        if reader == "sql":
            original, layout = sql_input(raw, day)
            require(
                all(rows[k][-1] == item[-1] for item in raw["data"] for k in [item[0]]),
                "preserve independent SQL amendment",
            )
        elif reader == "xlsx":
            original, layout = book_input(unpack(raw), day)
            if info["template"] != grant["template"]:
                rights.add("migrate")
                replacement = docs["template", reader]
                require(
                    replacement["id"] == grant["template"]
                    and digest(unpack(replacement["body"])) == info["replacement"],
                    "approved replacement edition",
                )
                migrated, new_layout = book_input(unpack(replacement["body"]), day)
                require(
                    migrated == original
                    and layout["manual"] == new_layout["manual"]
                    and new_layout["sheet"] in grant["template_sheets"],
                    "unchanged authorized template inputs",
                )
                docs["report", reader] = replacement["body"]
                layout["replacement"] = new_layout
            require(
                all(rows[k][-1] == v for k, v in layout["manual"].items()),
                "preserve independent sheet amendment",
            )
        else:
            original, layout = csv_input(raw, day)
            require(info["importer"] == grant["importer"], "authorized CSV schema")
        require(
            set(original) == set(rows) and (issued is None or issued == original),
            "consistent issued editions",
        )
        issued = original
        dependencies[reader] = {"binding": layout, "issued": digest(encode(raw))}
    authorize(grant, release["issued"], False, *rights)
    if strategy is None:
        from .search import propose

        program, visited = propose(lambda p: counterexample(p, policy, scale, pending))
    else:
        program, visited = strategy(policy, scale, pending)
    if issued is None:
        raise ValueError("No input reader")
    desired = prove(program, rows, policy, scale, pending)
    require(all(issued[k] == desired[k] for k in grant["protected"]), "protected result")
    require(
        all(v == issued[k] or k in grant["mutable"] for k, v in desired.items()),
        "approved edit population",
    )
    proof = {
        "rule": policy,
        "unit": scale,
        "pending": pending,
        "fields": sources,
        "dependencies": dependencies,
        "program": asdict(program),
        "release": digest(encode({k: v for k, v in release.items() if k != "epoch"})),
        "examined": visited,
        "events": events,
        "inputs": rows,
        "before": issued,
        "after": desired,
        "rights": sorted(rights),
    }
    if not render:
        return proof
    output = {}
    for reader in grant["readers"]:
        raw = docs["report", reader]
        if reader == "sql":
            output[reader] = sql_result(program, rows, day, events)
        elif reader == "csv":
            output[reader] = csv_result(raw.encode(), day, desired, issued)
        else:
            output[reader] = book_result(unpack(raw), program, rows, desired, day)
    return proof, output
