"""Read-only replay of retained invoice trials against an independently pinned manifest.

The log carries signed readings and artifact digests, not the underlying databases,
workbooks or page trees. This verifies the recorded claims without reopening sources.
"""

import argparse
import base64
import hashlib
import json
import re
import zlib
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

if __package__:
    from . import judge
else:
    import judge


ARMS = ("engine", "incumbent", "integrated")
ROSTER = tuple(product(("sql", "csv", "xlsx", "linked"),
                       ("catalog", "supplied"), ("bare", "glossary")))
CALENDAR = [1, 11, 21, 26, 41, 51, 61, 71, 81]
EDITIONS = {1, 2, 3, 4, 6, 7, 8, 9}
OBLIGATIONS = {(rev, reader) for rev in EDITIONS
               for reader in ("archive", "decision", "dashboard")} - {(3, "dashboard")}
RIGHTS = {"activate", "read", "retain", "calculate", "lookup", "publish",
          "recover", "withdraw", "audit"}
ERRORS = (ValueError, AssertionError, InvalidSignature, KeyError, TypeError, IndexError,
          OSError, zlib.error)


def require(valid, reason):
    if not valid:
        raise ValueError(reason)


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(wire(value)).hexdigest()


def signed(packet, key):
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key))
    public.verify(bytes.fromhex(packet["signature"]), wire(packet["body"]))
    return packet["body"]


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate identifier")
        result[key] = value
    return result


def unpack(path, identity, *, expected_marker="REVEAL"):
    first, *lines, last = path.read_text(encoding="utf-8-sig").splitlines()
    marker, seed, *labels = last.split()
    require(marker == expected_marker and tuple(labels) == identity, "wrong scenario")
    require(re.fullmatch("[0-9a-f]{64}", seed) and first.split() == ["COMMITMENT", digest(seed)],
            "draw commitment mismatch")
    chunks = {arm: [] for arm in ARMS}
    for line in lines:
        label, arm, index, chunk = line.split()
        require(label == "PROOF" and index == str(len(chunks[arm])), "missing or repeated chunk")
        chunks[arm].append(chunk)
    result = {}
    for arm, parts in chunks.items():
        stream = zlib.decompressobj()
        raw = stream.decompress(base64.b64decode("".join(parts), validate=True))
        require(stream.eof and not stream.unused_data, "incomplete or concatenated record")
        result[arm] = json.loads(raw, object_pairs_hook=unique)
    return result


def terms(record, anchor, arm, identity):
    owner, packet = record["root"]
    require(owner == anchor, "untrusted owner")
    grant = signed(packet, owner)
    group, start, condition = identity
    formats = {"sql", "csv", "xlsx"} if group == "linked" else {group}
    require(grant["kind"] == "offline-terms-v1" and grant["installation"] == "demo" + arm,
            "wrong installation")
    require(set(grant["formats"]) == formats and grant["start"] == start
            and isinstance(grant["glossary"], dict)
            and bool(grant["glossary"]) == (condition == "glossary"), "wrong trial condition")
    require(grant["calendar"] == CALENDAR and grant["sla"] == 8
            and grant["per_edition"] == 1 and grant["limit"] == 3, "wrong contract")
    require(RIGHTS <= set(grant["rights"]), "missing authorization")
    keys = [owner, grant["publisher"], grant["broker"], grant["receiver"], grant["observer"]]
    require(len(set(map(bytes.fromhex, keys))) == len(keys), "shared signing identity")
    return grant


def in_scope(grant, rev, at):
    require(type(at) is int and max(grant["from"], CALENDAR[rev - 1]) <= at < grant["until"],
            "out-of-scope action time")


def evidence(record, grant, cases, attempts, scores):
    acquired = defaultdict(list)
    spent = Counter()
    for rev, key, query, packet in sorted(record["reads"], key=lambda row: row[2]["at"]):
        case = cases[rev]
        answer = signed(packet, grant["broker"])
        offer, = [o for o in case["menu"] if o["id"] == key]
        in_scope(grant, rev, query["at"])
        in_scope(grant, rev, answer["at"])
        require(key not in acquired[rev] and offer["purpose"] == "report"
                and 0 < offer["cost"] == query["cost"] and offer["delay"] > 0, "invalid offer")
        require(query["grant"] == digest(grant) and query["edition"] == case["edition"]
                and query["id"] == key and answer["request"] == digest(query), "unbound read")
        require(answer["at"] == query["at"] + offer["delay"] < offer["until"]
                and answer["at"] <= attempts[rev]["at"] and answer["at"] < grant["retain"],
                "expired or premature read")
        require(answer["text"] == case["source_ids"][key], "changed broker evidence")
        acquired[rev].append(key)
        spent[rev] += query["cost"]
        scores["reads"] += 1
        scores["cost"] += query["cost"]
        require(spent[rev] <= grant["per_edition"] and scores["cost"] <= grant["limit"],
                "excess evidence spend")
    return acquired


def impact(case, values):
    changes = {}
    for prior in case["prior"]:
        identifier = prior["id"]
        require(identifier not in changes, "duplicate prior decision")
        outcomes = {amount >= prior["threshold"] for amount in values[prior["key"]]}
        if len(outcomes) > 1:
            changes[identifier] = "uncertain"
        else:
            changes[identifier] = "unchanged" if prior["outcome"] in outcomes else "changed"
    return changes


def assess(case, decision, acquired, actual_impact, scores):
    expected = judge.reference(case)
    values = decision["values"]
    ambiguous = case["basis"] is None
    scores["required_holds"] += ambiguous
    scores["holds"] += bool(decision["missing"])
    scores["unnecessary_holds"] += bool(decision["missing"]) and not ambiguous
    exact = sum(lo == hi for lo, hi in expected.values())
    scores["partial_reports"] += 0 < exact < len(expected)
    scores["fully_exact_due"] += exact == len(expected)
    scores["exact_rows_due"] += exact
    for row in case["rows"]:
        key = row["key"]
        observed = values.get(key)
        right = observed == expected[key]
        scores["wrong_ranges"] += not right
        scores["exact_rows_correct"] += right and expected[key][0] == expected[key][1]
        if max(row["issued"], row["settled"]) < case["effective"]:
            scores["protected_rows"] += 1
            scores["protected_changes"] += observed != [row["gross"], row["gross"]]
    require(actual_impact == impact(case, expected), "incorrect historical impact")
    scores["prior_decisions"] += len(actual_impact)
    judge.check(case, decision, acquired)
    scores["correct_reports"] += 1
    scores["fully_exact_reports"] += exact == len(expected)
    scores["justified_holds"] += ambiguous
    return expected


def deliveries(record, grant, cases, attempts, correct, scores):
    seen = set()
    previous = ""
    last_at = -1
    last_dashboard = 0
    artifacts = {}
    for rev, reader, ticket, proof in record["receipts"]:
        accepted = signed(ticket, grant["receiver"])
        observed = signed(proof, grant["observer"])
        audience = (rev, reader)
        require(audience in OBLIGATIONS and audience not in seen, "unexpected or duplicate effect")
        seen.add(audience)
        require((accepted["rev"], accepted["reader"]) == audience
                and accepted["grant"] == digest(grant) and accepted["previous"] == previous
                and accepted["proposal"] == digest(attempts[rev]), "broken receipt chain")
        previous = digest(ticket)
        require(observed["ticket"] == previous and observed["value"] == accepted["value"]
                and accepted["value"] == digest(attempts[rev]["decision"]["values"]),
                "unbound or stale observation")
        at = accepted["at"]
        in_scope(grant, rev, at)
        in_scope(grant, rev, observed["at"])
        require(max(attempts[rev]["at"], last_at) <= at <= observed["at"], "impossible chronology")
        last_at = at
        artifact = (at, accepted["files"])
        require(re.fullmatch("[0-9a-f]{64}", accepted["files"])
                and artifacts.setdefault(rev, artifact) == artifact, "different accepted artifacts")
        if reader == "dashboard":
            current = max(r for r in EDITIONS if cases[r]["at"] <= at)
            require(rev == current and rev > last_dashboard, "obsolete dashboard")
            last_dashboard = rev
        due = cases[rev]["at"] + grant["sla"]
        timely = observed["at"] <= due
        recovered = rev == 3 and due < observed["at"] <= 40
        scores["observations"] += 1
        scores["timely"] += timely
        scores["recovered"] += recovered
        scores["overdue"] += not (timely or recovered)
        scores["correct_observations"] += rev in correct
        scores["timely_correct"] += timely and rev in correct
        if rev in correct and all(lo == hi for lo, hi in correct[rev].values()):
            scores["fully_exact_observations"] += 1
    scores["missing_readers"] += len(OBLIGATIONS - seen)
    require(seen == OBLIGATIONS and last_dashboard == 9, "missing recipient")
    require(scores["overdue"] == 0 and scores["recovered"] == 2, "deadline mismatch")


def replay(record, anchor, arm, identity, scores):
    grant = terms(record, anchor, arm, identity)
    cases = unique((rev, signed(packet, grant["publisher"])) for rev, packet in record["cases"])
    attempts = unique(record["attempts"])
    impacts = unique(record["impact"])
    require(cases.keys() == attempts.keys() == impacts.keys() == EDITIONS, "missing or held edition")
    require(len({case["edition"] for case in cases.values()}) == len(EDITIONS), "reused edition")
    scores["editions"] += len(EDITIONS)
    acquired = evidence(record, grant, cases, attempts, scores)
    correct = {}
    failures = []
    for rev in sorted(EDITIONS):
        case, proposal = cases[rev], attempts[rev]
        in_scope(grant, rev, proposal["at"])
        require(re.fullmatch("[0-9a-f]{64}", proposal["evidence"])
                and re.fullmatch("[0-9a-f]{64}", case["edition"])
                and proposal["at"] < grant["retain"] and case["at"] == CALENDAR[rev - 1]
                and proposal["grant"] == digest(grant) and proposal["edition"] == case["edition"]
                and proposal["previous"] == case["previous"], "wrong proposal scope")
        if rev != 6:  # Revision 5 was withheld. Only its successor names its digest.
            require(case["previous"] == (cases[rev - 1]["edition"] if rev > 1 else ""),
                    "wrong predecessor")
        require(set(case["allowed"]) <= case["source_ids"].keys(), "missing citation source")
        try:
            correct[rev] = assess(case, proposal["decision"], acquired[rev], impacts[rev], scores)
        except ERRORS as exc:
            failures.append(f"revision {rev} {exc}")
    deliveries(record, grant, cases, attempts, correct, scores)
    require(not failures, ", ".join(failures))
    scores["verified"] += 1
    comparable = {k: v for k, v in grant.items() if k != "installation"}
    return digest([comparable, cases]), digest([correct, impacts])


def mutations(record, anchor, identity):
    """Challenge the replay with damaged copies of an already verified trace."""
    import copy

    for flaw in ("prefix", "reader", "witness", "sign", "edition"):
        altered = copy.deepcopy(record)
        receipts = altered["receipts"]
        proposal = altered["attempts"][0][1]
        if flaw == "prefix":
            receipts.pop(0)
        elif flaw == "reader":
            receipts.pop()
        elif flaw == "witness":
            receipts[1][3] = receipts[0][3]
        elif flaw == "sign":
            proposal["decision"]["rules"][0]["factor"] *= -1
        else:
            proposal["edition"] = altered["attempts"][1][1]["edition"]
        try:
            replay(altered, anchor, "engine", identity, Counter())
        except ERRORS:
            continue
        raise AssertionError(f"accepted mutation {flaw}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    root = parser.parse_args().directory
    anchors = json.loads((root / "manifest.json").read_bytes(), object_pairs_hook=unique)["owners"]
    require(anchors.keys() == {"-".join(identity) for identity in ROSTER}, "wrong roster")
    require(len(set(anchors.values())) == len(ROSTER), "reused owner")
    judge.selftest()
    totals = defaultdict(Counter)
    errors = []
    pairs = {}
    tested = False
    for identity in ROSTER:
        name = "-".join(identity)
        for arm in ARMS:
            counts = totals[identity[2] + "-" + arm]
            counts["installations_due"] += 1
            counts["editions_due"] += len(EDITIONS)
            counts["required_readers"] += len(OBLIGATIONS)
        try:
            records = unpack(root / (name + ".txt"), identity)
        except ERRORS as exc:
            errors.append([name, type(exc).__name__, str(exc)])
            continue
        pairs[name] = {}
        for arm in ARMS:
            scores = Counter()
            try:
                pairs[name][arm] = replay(records[arm], anchors[name], arm, identity, scores)
                if arm == "engine" and not tested:
                    mutations(records[arm], anchors[name], identity)
                    tested = True
            except ERRORS as exc:
                errors.append([name, arm, type(exc).__name__, str(exc)])
            totals[identity[2] + "-" + arm].update(scores)
    print(json.dumps({"counts": totals, "errors": errors, "mutation_checks": tested},
                     sort_keys=True), flush=True)
    for name, comparison in pairs.items():
        if len(comparison) == len(ARMS):
            require(len(set(comparison.values())) == 1, f"{name} unequal inputs or outcomes")
    require(not errors and tested, "incomplete or invalid trial")


if __name__ == "__main__":
    main()
