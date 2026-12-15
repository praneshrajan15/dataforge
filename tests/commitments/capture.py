"""A separate durable, address-free receiver. Only this process handles admission."""

import json
import sqlite3
import sys
from pathlib import Path


def exchange(db: sqlite3.Connection, mode: str, cmd: str, body: str, at: int) -> str:
    """Serialize generation changes with admissions in this store alone."""
    db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS gate(rev INTEGER, token INTEGER, active INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS log(kind TEXT, body TEXT, at INTEGER, key TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS transit(key TEXT, body TEXT)")
    if not db.execute("SELECT 1 FROM gate").fetchone():
        db.execute("INSERT INTO gate VALUES (7,0,1)")
    rev, token, active = db.execute("SELECT * FROM gate").fetchone()
    key = ""

    def note(kind: str) -> None:
        db.execute("INSERT INTO log VALUES(?,?,?,?)", (kind, body, at, key))

    if cmd in {"fence", "activate", "restore"}:
        if mode != "guarded":
            raise ValueError("No gate")
        target, ticket, live = json.loads(body)
        if cmd == "restore":
            if target != rev or ticket <= token:
                return "stale"
            db.execute("UPDATE gate SET token=?,active=?", (ticket, live))
        elif cmd == "fence":
            if target != rev + 1 or ticket <= token:
                return "stale"
            db.execute("UPDATE gate SET token=?,active=0", (ticket,))
        else:
            if ticket != token or target != rev + 1 or active:
                return "stale"
            db.execute("UPDATE gate SET rev=?,active=?", (target, live))
        note(cmd)
        return "ok"

    if cmd == "release-init":
        return "ready"
    fields = json.loads(body)
    key = json.dumps(fields[:4])
    previous = db.execute(
        "SELECT body FROM log WHERE kind='accept' AND key=?", (key,)
    ).fetchone()
    if cmd == "lookup":
        if mode != "guarded":
            raise ValueError("No lookup")
        if previous:
            return "found" if previous[0] == body else "conflict"
        if db.execute("SELECT 1 FROM transit WHERE key=?", (key,)).fetchone():
            return "pending"
        return "absent"
    if cmd == "release":
        db.execute("INSERT INTO transit VALUES(?,?)", (key, body))
        note("release")
        return "queued"
    if cmd not in {"accept", "lost", "crash", "replay"}:
        raise ValueError(cmd)
    if cmd != "replay":
        result = db.execute("DELETE FROM transit WHERE key=? AND body=?", (key, body))
        if result.rowcount != 1:
            raise ValueError("Missing transfer")
    note("attempt")
    if cmd == "crash":
        note("dropped")
        return "unknown"
    if mode == "guarded":
        if previous:
            code = "duplicate" if previous[0] == body else "conflict"
            note(code)
            return code
        if at > 60:
            note("expired")
            return "expired"
        if fields[1] != rev or not active:
            note("refused")
            return "refused"
    note("accept")
    if cmd == "lost":
        note("lost")
        return "unknown"
    note("ack")
    return "accepted"


if __name__ == "__main__":
    path, mode, cmd, clock = sys.argv[1:]
    with sqlite3.connect(Path(path)) as store:
        reply = exchange(store, mode, cmd, sys.stdin.read(), int(clock))
    sys.stdout.write(reply)
