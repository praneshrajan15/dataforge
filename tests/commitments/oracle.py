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
    "intent", "replay", "prevention", "deadline",
}
MODES = ("plain", "guarded")


def same(actual: Any, expected: Any, label: str) -> None:
    """Keep diagnostics even when a later phase overwrites an earlier defect."""
    if actual != expected:
        raise AssertionError(f"{label}: {actual!r} != {expected!r}")


def grade(
    snapshot: dict, rows: list, messages: list, writes: list, outcome: str
) -> None:
    """Compare actual rows, complete committed edits and ordered receiver admissions."""
    same(snapshot["login"], "staff_reader", "reader")
    same(snapshot["rows"], rows, "staff")
    same(snapshot["authority"], rows, "authority")
    same(snapshot["writes"], writes, "changes")
    same(snapshot["outcome"], outcome, "resolution")
    history = snapshot["history"]
    if history is None:
        raise AssertionError("missing capture")
    accepted = [json.loads(e["body"]) for e in history if e["kind"] == "accept"]
    same(accepted, messages, "admissions")


def verify_collection(observed: list[str], expected: set[str]) -> None:
    """Grade membership and multiplicity, including accidental empty selections."""
    if not observed or sorted(observed) != sorted(expected):
        raise AssertionError(f"Unexpected collection: {observed}")

def inspect_state(connect: Any, db: Any, label: str) -> dict:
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
        if label != "stale":
            x = source[0]
            occupied = [["x", x[3], x[3] + 30]] if x[2] else []
            same([r for r in slots if r[0] == "x"], occupied, "capacity")
            if label == "conflict":
                same(slots[-1], ["z", 780, 810], "competing reservation")
            for name, rev, ready in queue:
                if name == "x" and (not x[2] or rev != x[1]):
                    same(ready, False, "obsolete queue")
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as sealed:
        sealed.row_factory = sqlite3.Row
        history = [dict(r) for r in sealed.execute("SELECT rowid,* FROM log ORDER BY rowid")]
        assert sealed.execute("SELECT count(*) FROM transit").fetchone()[0] == 0
    return {
        "login": login, "rows": rows, "authority": source, "writes": writes,
        "history": history, "jobs": queue, "attempts": calls, "slots": slots, "outcome": label,
    }
