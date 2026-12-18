"""Read-only operator inspection of a signed service observation and its retained snapshot."""

from __future__ import annotations

from typing import Any

from .certify import _evaluate, certify
from .ports import digest, read, require, wire


def explain(
    pin: str,
    authority: dict[str, Any],
    snapshot: dict[str, Any],
    proof: dict[str, Any],
    ticket: dict[str, Any],
    observation: dict[str, Any],
) -> dict[str, Any]:
    """Check an observed edition and exhibit a supporting allocation for each possible value.

    The caller supplies an independently trusted mandate digest. This function does not
    verify the full calendar, replay the publication chain or authorize a new effect.
    """
    require(pin == digest(authority), "unknown mandate")
    grant = read(authority, authority["body"]["owner"])
    receipt = read(ticket, grant["recipient"])
    seen = read(observation, grant["observer"])
    ctx = receipt["context"]
    require(
        grant["purpose"] == "service-v1"
        and ctx["grant"] == pin
        and ctx["snapshot"] == digest(snapshot)
        and receipt["proof"] == digest(proof)
        and seen["ticket"] == digest(ticket)
        and seen["at"] == ctx["at"]
        and seen["at"] < grant["until"],
        "changed evidence",
    )
    certify(snapshot, proof)
    require(
        "claims" in proof
        and wire(seen["claims"]) == wire(proof["claims"])
        and seen["prior"] == {i: proof["claims"]["prior" + i] for i, *_ in snapshot["prior"]},
        "unverified observation",
    )
    witnesses: dict[str, dict[int | None, int]] = {k: {} for k in seen["claims"]}
    for index, world in enumerate(proof["worlds"]):
        *rule, pairs = world
        row = _evaluate(snapshot["live"], tuple(rule), pairs)
        for ident, name, cutoff, prior in snapshot["prior"]:
            value = row[name]
            row["prior" + ident] = None if value is None else int((value >= cutoff) != prior)
        for k, value in row.items():
            witnesses[k].setdefault(value, index)
    dispositions = {}
    for k, options in seen["claims"].items():
        if options == [None]:
            state = "undefined"
        elif len(options) > 1:
            state = "unresolved"
        elif k.startswith("prior"):
            state = "changed" if options[0] else "unchanged"
        else:
            state = "exact"
        deadline = ctx["publication"] + snapshot["decision_due" if k.startswith("prior") else "due"]
        dispositions[k] = {
            "state": state,
            "due": deadline,
            "late": seen["at"] > deadline,
            "alternatives": [{"value": v, "world": witnesses[k][v]} for v in options],
        }
    return {
        "edition": ctx["rev"],
        "readers": receipt["readers"],
        "observed": seen["at"],
        "results": dispositions,
        "worlds": proof["worlds"],
    }
