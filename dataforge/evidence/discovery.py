"""Rebuild a bounded decision for every original key without accepting worker premises."""

from __future__ import annotations

from pathlib import Path

from dataforge.evidence.authority import (
    DAY,
    NAME,
    Record,
    admit,
    digest,
    mandate,
    matches,
    read,
    require,
    wire,
)
from dataforge.evidence.coverage import check_catalog, ledger, outstanding
from dataforge.evidence.decision import _join, decide, inquiries
from dataforge.evidence.documents import index
from dataforge.evidence.history import ancestry
from dataforge.evidence.receiver import check_claim
from dataforge.evidence.requests import choose, fetch
from dataforge.transactions.conservation import records
from dataforge.transactions.strict_json import decode


def reconstruct(
    target: Path,
    grant: Path,
    sources: Path,
    *,
    pending: str | None = None,
    attempts: list[Record] | None = None,
) -> Record:
    """Resolve all protected inputs before selecting any edits, including on recheck."""
    before, policy = read(target), read(grant)
    partial = attempts is not None
    permit = mandate(policy, target, before, partial=partial)
    touched = ancestry(target, permit["previous"], pending=pending, grant=permit)
    bundle = read(sources)
    capture = admit(permit, bundle, partial=partial)
    packet = decode(bundle)
    replies: dict[str, str] = {}
    spent = 0
    if attempts is not None:
        require(digest(bundle) == permit["capture_sha256"], "Changed source edition.")
        body = packet["charter"]["body"]
        require(
            not capture.documents.keys() & body["catalog"].keys(),
            "Unmetered page in initial capture.",
        )
        replies, spent = ledger(packet, permit, attempts)
        capture = admit(permit, wire(packet), partial=True)
        require(
            all(r == "unavailable" or p in capture.documents for p, r in replies.items()),
            "Unverified response.",
        )
    header, *rows = records(before)
    column = permit["column"]
    names = {capture.key, capture.date, column}
    require(
        len(names) == 3 and names <= set(header) and all(matches(k, NAME) for k in header),
        "Invalid identity, date or objective column.",
    )
    require(
        0 < len(rows) <= 512 and len(header) <= 64,
        "Export exceeds supported dimensions or is empty.",
    )

    protected = [{k: v for k, v in zip(header, row, strict=True) if k != column} for row in rows]
    require(digest(wire(protected)) == capture.anchors, "Uncertified keys or protected inputs.")

    def evaluate() -> list[Record]:
        facts = index(capture, column, header, permit["as_of"])
        require(
            sum(len(f.where) + 1 for f in facts.facts) * len(rows) <= 250000,
            "Join budget exhausted.",
        )
        if partial:
            check_catalog(packet, permit, capture, header, facts)
        seen = set()
        decisions = []
        for i, fields in enumerate(rows):
            row = dict(zip(header, fields, strict=True))
            key, date = row[capture.key], row[capture.date]
            require(
                key.strip() and key not in seen and matches(date, DAY), "Ambiguous key or date."
            )
            seen.add(key)
            result = decide(facts, row, int(date), column)
            result.update(row=i, key=key, column=column, day=int(date))
            if partial:
                missing = outstanding(packet["charter"]["body"], capture, row)
                if missing:
                    # Only for ordering. An observed relationship can narrow the
                    # possible notices but cannot discharge an unread partition.
                    values = {k: v for k, v in row.items() if k != column}
                    _join(
                        [
                            f
                            for f in facts.facts
                            if f.role == "history"
                            and column not in f.data
                            and f.start <= int(date) < f.end
                        ],
                        values,
                        [],
                    )
                    paths = []
                    for clause in facts.facts:
                        if clause.role != "notices" or not clause.start <= int(date) < clause.end:
                            continue
                        if any(values.get(k) and values[k] != v for k, v in clause.where.items()):
                            continue
                        channels = clause.data["channels"].split()
                        if clause.data["mode"] == "unsupported" or any(
                            c in facts.gaps and c not in facts.absent for c in channels
                        ):
                            paths.append(["unresolved"])
                        else:
                            paths.append(
                                sorted({p for c in channels for p in facts.absent.get(c, set())})
                            )
                    if result["reason"] in {
                        "conflicting notices",
                        "conflicting case decisions",
                        "conflicting history",
                        "conflicting calibrations",
                        "conflicting readings",
                        "optional entry needs an explicit decision before removal",
                        "unit differs from notice",
                        "uncertainty exceeds the permitted tolerance",
                        "no exact answer at the stated precision",
                        "need positive scale and rate",
                    }:
                        paths = []
                    result["paths"] = paths
                    result.update(
                        action="hold",
                        new=row[column],
                        needs=missing,
                        reason="unread primary partition",
                        questions={"primary": "missing " + " ".join(missing)},
                    )
                elif result["action"] != "hold":
                    # Check the exclusion witness even if forward discovery missed an alternative.
                    for ref in set(packet["charter"]["body"]["files"]) - capture.documents.keys():
                        scope = packet["charter"]["body"]["catalog"][ref]["scope"]
                        require(
                            any(row[k] and row[k] != v for k, v in scope.items()),
                            "Unresolved partition.",
                        )
            if result["action"] == "repair":
                required = (
                    "amend" if (i, column) in touched else "replace" if row[column] else "fill"
                )
                result["effect"] = required
                if required not in permit["effects"] or (
                    not result["new"] and "clear" not in permit["effects"]
                ):
                    result.update(
                        action="hold",
                        new=row[column],
                        reason="missing permission for "
                        + (required if required not in permit["effects"] else "clear"),
                    )
            if result["action"] != "hold":
                check_claim(facts, row, result, permit["effects"], (i, column) in touched)
            decisions.append(result)
        return decisions

    decisions = evaluate()
    if partial:
        queries, outcome = list(replies), "recorded attempts"
    else:
        budget = min(permit["queries"], permit["limit"] - len(packet["materials"]))
        queries, outcome = choose(decisions, budget)
    if queries and not partial:
        augmented, replies = fetch(sources, bundle, queries)
        capture = admit(permit, augmented)
        decisions = evaluate()
    proof: Record = {
        "version": permit["v"],
        "reader": permit["reader"],
        "edition": permit["edition"],
        "as_of": permit["as_of"],
        "previous": permit["previous"],
        "root": permit["root"],
        "anchors": capture.anchors,
        "source_sha256": digest(before),
        "grant_sha256": digest(policy),
        "sources_sha256": digest(bundle),
        "column": column,
        "key_column": capture.key,
        "date_column": capture.date,
        "documents": {
            h: [d["name"], d["issuer"], d["recorded"]] for h, d in capture.documents.items()
        },
        "registers": {k: sorted(ids) for k, (_, ids) in capture.closures.items()},
        "queries": queries,
        "request_status": outcome,
        "replies": replies,
        "excluded": capture.rejected,
        "decisions": decisions,
        "inquiries": inquiries(decisions),
        "write": any(d["action"] == "repair" for d in decisions),
    }
    if partial:
        proof.update(spent=spent, transcript=digest(wire(attempts)))
    proof["digest"] = digest(wire(proof))
    require(len(wire(proof)) <= 2**20, "Evidence preview exceeds 1 MiB.")
    return proof


def plan(target: Path, grant: Path, sources: Path) -> Record:
    """Inspect a synthetic export, trusted standing permission and original materials."""
    return reconstruct(target, grant, sources)


def verify(target: Path, grant: Path, sources: Path, proposal: Record) -> Record:
    """Reopen all sources and reject any omission, invented path or forged conclusion."""
    expected = plan(target, grant, sources)
    if wire(expected) != wire(proposal):
        raise ValueError("The supplied plan differs from the receiver reconstruction.")
    return expected
