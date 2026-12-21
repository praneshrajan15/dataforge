"""Offline edition 2. A steward owns the allowance, observations and verifier."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from dataforge.evidence import chains, forks, routes, streams
from dataforge.evidence.authority import Record, digest, mandate, read, require, tick, wire
from dataforge.evidence.discovery import reconstruct
from dataforge.evidence.effect import _bound_record, _commit
from dataforge.evidence.history import ancestry, state
from dataforge.evidence.strategy import discover, evaluate, next_page, prerequisites, validate
from dataforge.transactions.files import atomic_write_bytes, source_path_lock
from dataforge.transactions.log import sha256_file
from dataforge.transactions.strict_json import decode

Selector = Callable[[Record, Record, Record, list[Record], int], tuple[str, Record] | None]


def _clock(grant: Path, permit: Record) -> int:
    now = tick(decode(read(grant.with_suffix(".clock"))))
    require(permit["as_of"] <= now <= permit["expires"], "Expired or invalid inspection clock.")
    return now


def _location(target: Path, permit: Record) -> Path:
    # One allocation per installation, principal, target and edition. Editing a
    # grant, changing available pages or starting a new process never refills it.
    slot = digest(wire([str(target), permit["root"], permit["edition"]]))
    path = state(target) / "inquiries" / (slot + ".json")
    require(
        path.resolve() == path and not path.with_suffix(".head").is_symlink(),
        "Redirected investigation state.",
    )
    return path


def _save(path: Path, record: Record) -> None:
    raw = wire(record)
    require(len(raw) <= 2**20, "Investigation record exceeds 1 MiB.")
    atomic_write_bytes(path, raw)
    atomic_write_bytes(path.with_suffix(".head"), digest(raw).encode())
    require(read(path) == raw, "Unconfirmed investigation record.")


def _load(path: Path) -> Record:
    raw = read(path)
    require(digest(raw).encode() == read(path.with_suffix(".head")), "Changed investigation head.")
    record: Record = decode(raw)
    require(
        record["status"] == "sealed", "Interrupted inquiry. Preserve the allowance and reconcile."
    )
    return record


def _history(target: Path, permit: Record) -> tuple[list[Record], list[list[Record]], set[str]]:
    """Only confirmed, active local receipts may teach. Rebuild after any undo."""
    if "stream" in permit:
        return streams.history(permit)
    previous = permit["previous"]
    history = []
    episodes: list[list[Record]] = []
    newer: set[tuple[int | None, str]] = set()
    while previous:
        txn = previous["txn_id"]
        path = state(target) / "approved-batches" / (txn + ".json")
        batch, record = _bound_record(target, path, txn)
        require(
            sha256_file(path) == previous["head"] and record["status"] == "applied",
            "Stale learning history.",
        )
        changes = {(edit.row, edit.column) for edit in batch.edits}
        auth = record["source_authorization"]
        if not isinstance(auth, dict):
            raise ValueError("Invalid authority.")
        proof = decode(auth["decisions_json"])
        if proof["version"] == 2 and "stream" not in proof["search"] and not changes & newer:
            history.append(proof["search"]["lessons"])
            if "chains" in proof["search"] and len(episodes) < 16:
                episodes.append(proof["search"]["chains"]["observed"])
        newer.update(changes)
        previous = proof["previous"]
    lessons = [e for batch_lessons in reversed(history) for e in batch_lessons]
    return lessons[-96:], list(reversed(episodes)), forks.retired(lessons)


def profile(target: Path, grant: Path, *, whole: bool = False) -> Record:
    """Export only current structural preferences under the next edition's grant."""
    policy = read(grant)
    permit = mandate(policy, target, read(target), partial=True)
    require("stream" not in permit, "Standing history is local and revocable.")
    _clock(grant, permit)
    ancestry(target, permit["previous"], grant=permit)
    lessons, episodes, _ = _history(target, permit)
    rules = chains.learn(episodes)["rules"] if whole else discover(lessons)
    require(policy == read(grant), "Changed export mandate.")
    mandate(policy, target, read(target), partial=True)
    ancestry(target, permit["previous"], grant=permit)
    _clock(grant, permit)
    return {"version": 2 if whole else 1, "rules": rules}


def _validate(
    target: Path, grant: Path, sources: Path, record: Record, pending: str | None = None
) -> Record:
    permit = mandate(read(grant), target, read(target), partial=True)
    plan = reconstruct(target, grant, sources, attempts=record["attempts"], pending=pending)
    require(
        plan["grant_sha256"] == record["grant"] and plan["sources_sha256"] == record["sources"],
        "Changed investigation inputs.",
    )
    current = _clock(grant, permit)
    if "stream" in permit:
        rights = streams.active(permit)
        require(record["standing"] == digest(wire(rights)), "Standing policy changed.")
    require(current >= record["clock"], "Clock moved backwards.")
    return plan


def replay(target: Path, grant: Path, sources: Path, *, pending: str | None = None) -> Record:
    """Recheck released originals against live authority without planning or acquiring."""
    permit = mandate(read(grant), target, read(target), partial=True)
    path = _location(target, permit)
    record = _load(path)
    plan = _validate(target, grant, sources, record, pending)
    require(plan["digest"] == record["verdict"], "Observation no longer supports the plan.")
    plan["search"] = record["search"]
    plan["investigation_head"] = digest(wire(record))
    del plan["digest"]
    plan["digest"] = digest(wire(plan))
    require(len(wire(plan)) <= 2**20, "Evidence preview exceeds 1 MiB.")
    return plan


def _release(sources: Path, page: str) -> Record | None:
    # The trusted broker reads just the approved file. No executable instructions
    # or user code are passed to this process.
    result = subprocess.run(
        [sys.executable, "-I", "-m", "dataforge.evidence.broker", str(sources), page],
        capture_output=True,
        check=False,
        timeout=10,
    )
    require(result.returncode == 0, "Unable to release the page. Preserve the reservation.")
    value: Record | None = decode(result.stdout)
    return value


def _acquire(
    target: Path,
    grant: Path,
    sources: Path,
    *,
    profile: list[Record] | None = None,
    chain_rules: list[Record] | None = None,
    pair_rules: list[Record] | None = None,
    route_rules: list[Record] | None = None,
    select: Selector = next_page,
    release: Callable[[Path, str], Record | None] = _release,
) -> Record:
    policy = read(grant)
    permit = mandate(policy, target, read(target), partial=True)
    path = _location(target, permit)
    with streams.guard(permit), source_path_lock(path):
        if path.exists() or path.with_suffix(".head").exists():
            return replay(target, grant, sources)
        raw = read(sources)
        packet = decode(raw)
        clock = _clock(grant, permit)
        attempts: list[Record] = []
        search: Record = {"lessons": [], "steps": []}
        record: Record = {
            "status": "open",
            "grant": digest(policy),
            "sources": digest(raw),
            "clock": clock,
            "attempts": attempts,
            "search": search,
        }
        if "stream" in permit:
            rights = streams.active(permit)
            record["standing"] = digest(wire(rights))
            search.update(
                stream=streams.scope(permit),
                release=permit["stream"]["release"],
                grant=digest(wire(permit)),
                learn=rights["learn"],
            )
        plan = _validate(target, grant, sources, record)
        catalog = packet["charter"]["body"]["catalog"]
        initial = plan
        tests = chains.describe(packet, initial)
        lessons, episodes, retired = _history(target, permit)
        review = evaluate(lessons)
        learned = validate(review["rules"])
        imported = validate([] if profile is None else profile)
        rules = learned if review["challenge"] >= 4 else imported
        search["review"] = review
        search.update(
            rules=rules, origin="local" if learned else "transfer" if rules else "fallback"
        )
        estimates = None
        repairs = None
        untrained = None
        delivery = None
        if route_rules is not None:
            require(
                profile is None and chain_rules is None and pair_rules is None,
                "Choose only one profile version.",
            )
            review = routes.forecast(tests, lessons, episodes, route_rules)
            search.update(routes=review, rules=[], origin="routes")
            estimates, delivery = review["units"], review["delivery"]
            repairs = review["repairs"]
            untrained = routes.forecast(tests, [], [], [])
            rules = []
        advice = []
        if pair_rules is not None:
            require(profile is None and chain_rules is None, "Choose only one profile version.")
            advice = [r for r in forks.validate(pair_rules) if r["prefer"] not in retired]
            search["pairs"] = {"active": advice, "retired": sorted(retired)}
        if chain_rules is not None:
            require(profile is None, "Choose only one profile version.")
            adaptation = chains.adapt(episodes, chain_rules)
            estimates = chains.weights(tests, adaptation["active"])
            search["chain_review"] = adaptation
        streams.reserve(permit)
        _save(path, record)
        while True:
            now = max(clock, record["clock"])
            if advice:
                proposal = forks.choose(permit, packet, plan, rules, now, advice)
            elif estimates is None:
                proposal = select(permit, packet, plan, rules, now)
            else:
                proposal = next_page(
                    permit,
                    packet,
                    plan,
                    rules,
                    now,
                    estimates=estimates,
                    delivery=delivery,
                    repairs=repairs,
                )
                if untrained is not None and proposal is not None:
                    neutral = next_page(
                        permit,
                        packet,
                        plan,
                        [],
                        now,
                        delivery=untrained["delivery"],
                        estimates=untrained["units"],
                        repairs=untrained["repairs"],
                    )
                    proposal[1]["without_learning"] = neutral[0] if neutral else None
            if proposal is None:
                break
            page, features = proposal
            require(
                page in permit["available"] and page not in plan["queries"], "Denied inspection."
            )
            # Reserve the entire cost durably before handing a request to the broker.
            attempt: Record = {"id": page, "reply": None, "at": now}
            attempts.append(attempt)
            record["status"] = "reserved"
            observed = _clock(grant, permit)
            require(record["clock"] <= observed <= now, "Clock changed before release.")
            record["clock"] = observed
            _validate(target, grant, sources, record)
            _save(path, record)
            _validate(target, grant, sources, record)
            attempt["reply"] = release(sources, page)
            clock = now + catalog[page]["cost"]
            future = _validate(target, grant, sources, record)
            current = _clock(grant, permit)
            require(current >= record["clock"], "Clock moved backwards.")
            record["clock"] = current
            gain = sum(
                a["action"] == "hold" and b["action"] != "hold"
                for a, b in zip(plan["decisions"], future["decisions"], strict=True)
            )
            event = {**features, "success": attempt["reply"] is not None, "gain": gain}
            event.pop("without_learning", None)
            if "pair_role" in event and event["success"] and not gain:
                outcomes = chains.observe(plan, future, chains.describe(packet, plan))
                # Even a zero gain cannot veto advice if every outcome was censored.
                event["pair_miss"] = bool(outcomes["observed"])
            search["lessons"].append(event)
            search["steps"].append(
                {
                    "page": page,
                    "remaining": permit["budget"] - future["spent"],
                    "affected": [d["key"] for d in plan["decisions"] if page in prerequisites(d)],
                    "reason": features,
                }
            )
            plan = future
            record["status"] = "open"
            _save(path, record)
        search["chains"] = chains.observe(initial, plan, tests)
        record.update(status="sealed", verdict=plan["digest"])
        _save(path, record)
        return replay(target, grant, sources)


def collect(
    target: Path,
    grant: Path,
    sources: Path,
    *,
    profile: list[Record] | None = None,
    chain_rules: list[Record] | None = None,
    pair_rules: list[Record] | None = None,
    route_rules: list[Record] | None = None,
) -> Record:
    """Spend an inspection grant once, returning the same sealed result on restart."""
    return _acquire(
        target,
        grant,
        sources,
        profile=profile,
        chain_rules=chain_rules,
        pair_rules=pair_rules,
        route_rules=route_rules,
    )


def apply(target: Path, grant: Path, sources: Path, expected: str) -> Record:
    """Commit only an unchanged, independently reconstructed sealed preview."""
    original = read(grant)
    permit = mandate(original, target, read(target), partial=True)

    def rebuild(pending: str | None) -> Record:
        require(read(grant) == original, "Changed write grant.")
        return replay(target, grant, sources, pending=pending)

    with streams.guard(permit):
        streams.confirm(permit)
        result = _commit(target, expected, rebuild)
        if result["status"] == "applied" and "stream" in permit:
            try:
                streams.confirm(permit, result)
            except (OSError, ValueError):
                result.update(status="unresolved", reason="Reconcile the stream receipt.")
        return result


def process(
    target: Path,
    grant: Path,
    sources: Path,
    *,
    profile: list[Record] | None = None,
    chain_rules: list[Record] | None = None,
    pair_rules: list[Record] | None = None,
    route_rules: list[Record] | None = None,
) -> Record:
    """Run one authorized investigation and any separately authorized changes."""
    plan = collect(
        target,
        grant,
        sources,
        profile=profile,
        chain_rules=chain_rules,
        pair_rules=pair_rules,
        route_rules=route_rules,
    )
    if not plan["write"]:
        held = any(d["action"] == "hold" for d in plan["decisions"])
        return {"status": "held" if held else "preserved", "plan": plan}
    return {**apply(target, grant, sources, plan["digest"]), "plan": plan}
