"""Grade independent observations, including effects hidden by a correct final row."""

import json
from typing import Any

# Literal business expectations. No imports from the worker, converter or capture.
NOON = ["x", 7, "guest", "remind", "12:00", "UTC"]
MOVED = ["x", 8, "guest", "remind", "13:00", "UTC"]
RETURN = ["x", 9, "guest", "remind", "12:00", "UTC"]
NEIGHBOR = ["y", 1, True, 900, "s2"]
INITIAL = [["x", 7, True, 720, "s1"], NEIGHBOR]
CANCEL = [["x", 8, False, 720, "s1"], NEIGHBOR]
LATER = [["x", 8, True, 780, "s1"], NEIGHBOR]
BACK = [["x", 9, True, 720, "s1"], NEIGHBOR]
REPAIRED = [["x", 7, True, 720, "s3"], NEIGHBOR]

# Collected independently of the test parametrization.
CASES = {
    "cancel", "flight", "move", "return", "keep", "compensate",
    "unknown-active", "unknown-cancel", "conflict", "late", "fence",
    "intent", "replay", "prevention", "deadline", "withdraw", "late-arrival",
}
MODES = ("plain", "guarded")


def same(actual: Any, expected: Any, label: str) -> None:
    """Keep diagnostics even when a later phase overwrites an earlier defect."""
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")


def grade(
    snapshot: dict, rows: list, messages: list, writes: list
) -> None:
    """Compare actual rows, complete committed edits and ordered receiver admissions."""
    same(snapshot["login"], "staff_reader", "reader")
    same(snapshot["rows"], rows, "staff")
    same(snapshot["authority"], rows, "authority")
    same(snapshot["writes"], writes, "changes")
    same(snapshot["alignment"], "aligned", "resolution")
    history = snapshot["history"]
    if history is None:
        raise AssertionError("missing capture")
    accepted = [json.loads(e["body"]) for e in history if e["kind"] == "accept"]
    same(accepted, messages, "admissions")


def verify_collection(observed: list[str], expected: set[str]) -> None:
    """Grade membership and multiplicity, including accidental empty selections."""
    if not observed or sorted(observed) != sorted(expected):
        raise AssertionError(f"Unexpected collection: {observed}")


def inspect_state(connect: Any, db: Any, phase: str) -> dict:
    """Only the grader can read the full durable receiver history."""
    import sqlite3

    with connect("staff_reader") as reader:
        reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        login = reader.execute("SELECT current_user").fetchone()[0]
        rows = [list(row) for row in reader.execute("SELECT * FROM staff_schedule ORDER BY id")]
        source = [list(row) for row in reader.execute("SELECT * FROM source_schedule ORDER BY id")]
    with connect("fixture") as audit:
        writes = [r[0] for r in audit.execute("SELECT item FROM edits ORDER BY seq")]
        queue = [list(r) for r in audit.execute("SELECT * FROM jobs ORDER BY id,rev")]
        calls = [list(r) for r in audit.execute("SELECT * FROM attempts ORDER BY id,rev")]
        slots = [list(r) for r in audit.execute(
            "SELECT id,lower(span),upper(span) FROM booking_slot ORDER BY id")]
        same([r for r in queue if r[0] != "x"], [["y", 1, True]], "neighbor queue")
        same([r for r in slots if r[0] == "y"], [["y", 900, 930]], "other slot")
        assert all(r[0] == "x" and r[2:4] == ["guest", "remind"] for r in calls)
        if phase != "stale":
            x = source[0]
            occupied = [["x", x[3], x[3] + 30]] if x[2] else []
            same([r for r in slots if r[0] == "x"], occupied, "capacity")
            if phase == "conflict":
                same(slots[-1], ["z", 780, 810], "competing reservation")
            for name, rev, ready in queue:
                confirmed = any(a[:2] == [name, rev] and a[-1] == "confirmed" for a in calls)
                if name == "x" and (not x[2] or rev != x[1] or confirmed):
                    same(ready, False, "obsolete queue")
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as sealed:
        sealed.row_factory = sqlite3.Row
        history = [dict(r) for r in sealed.execute("SELECT rowid,* FROM log ORDER BY rowid")]
        assert sealed.execute("SELECT count(*) FROM transit").fetchone()[0] == 0
    return {
        "login": login, "rows": rows, "authority": source, "writes": writes,
        "history": history, "jobs": queue, "attempts": calls, "slots": slots,
    }


def audit_effects(trace: list, case: str, mode: str) -> dict:
    """Reconstruct authority at each transfer. Cross-check both durable and caller records."""
    history = trace[-1][4]["history"]
    head, active = 7, True
    expired = stale = unauthorized = blocked = late = 0
    releases, arrivals, authority = [], [], []
    for _, at, actor, action, detail in trace:
        if actor == "owner" and action == "binding":
            head, active, _, delay = detail
            late += int(delay > 30)
        if actor == "owner" and action == "blocked":
            blocked += 1
        if actor != "transport" or action not in {"release", "arrival"}:
            continue
        body = detail[0]
        allowed = active and head == json.loads(body)[1]
        if action == "release":
            releases.append((body, at))
            unauthorized += int(not allowed or at > 60)
            continue
        arrivals.append((body, at))
        authority.append(allowed)

    def entries(kind: str) -> list:
        return [(e["body"], e["at"]) for e in history if e["kind"] == kind]

    same(entries("release"), releases, "durable handoffs")
    same(entries("attempt"), arrivals, "durable attempts")
    admissions = entries("accept")
    # Resolve each attempt by ordinal, including identical retries in the same second.
    positions = [i for i, event in enumerate(history) if event["kind"] == "attempt"]
    matched = []
    for index, valid in zip(positions, authority, strict=True):
        disposition = history[index + 1]
        same(disposition["body"], history[index]["body"], "attempt identity")
        if disposition["kind"] == "accept":
            matched.append((disposition["body"], disposition["at"]))
            stale += int(not valid)
            expired += int(disposition["at"] > 60)
    same(matched, admissions, "unattributed admission")
    guarded = mode == "guarded"
    expected_stale = case == "early-check" or (not guarded and case in {"flight", "fence"})
    same(stale, int(expected_stale), "obsolete admissions")
    same(unauthorized, int(case == "early-check"), "unauthorized releases")
    same(expired, int(case == "late-arrival" and not guarded), "late admissions")
    same(late, int(case == "late"), "late amendments")
    same(blocked, int(case in {"late", "conflict"}), "blocked amendments")
    refused = len(entries("refused"))
    same(refused, int(guarded and case in {"flight", "fence", "withdraw"}), "refused")
    same(len(entries("expired")), int(guarded and case == "late-arrival"), "expired")
    same(len(entries("lost")), int(case.endswith("-after")), "lost acknowledgments")
    same(len(entries("dropped")), int(case.endswith("-before")), "drops")
    for status in ("duplicate", "conflict"):
        same(len(entries(status)), int(guarded and case == "replay"), status)
    attempts = sum(len(entries(k)) for k in (
        "accept", "dropped", "duplicate", "conflict", "refused", "expired"
    ))
    same(len(arrivals), attempts, "unresolved transfer")
    same(len(releases) + 2 * int(guarded and case == "replay"), attempts, "transfer count")
    final = trace[-1][4]
    flags = []
    if case == "late":
        flags.append("late amendment")
    if case.startswith("unknown") and not guarded:
        flags.append("unknown attempt")
    if case in {"late", "early-check"} or (
        guarded and case == "unknown-cancel-after"
    ) or (not guarded and case in {"flight", "fence"}):
        flags.append("prior admission")
    if case == "deadline" or (case == "late-arrival" and guarded):
        flags.append("missed reminder")
    if case == "late-arrival" and not guarded:
        flags.append("late receipt")
    same(final["review"], flags, "operator attention")
    same([j for j in final["jobs"] if j[0] == "x" and j[-1]],
         [["x", 7, True]] if case == "intent" else [], "ready work")
    same([a[1] for a in final["attempts"] if a[-1] == "unknown"],
         [7] if "unknown attempt" in flags else [], "unresolved attempts")
    return {
        "handoffs": len(releases), "attempts": attempts, "admissions": len(admissions),
        "unauthorized_handoffs": unauthorized, "obsolete_admissions": stale,
        "late_admissions": expired, "refusals": refused, "expirations": len(entries("expired")),
        "blocked_amendments": blocked, "late_amendments": late,
    }
