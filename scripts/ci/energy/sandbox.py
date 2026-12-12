"""Exercise an additive receiver in a private temporary directory only."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


class ConflictError(Exception):
    pass


def stamp(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reopen(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("pragma integrity_check").fetchone() != ("ok",):
            raise ValueError("Damaged replay file")
        return set(db.execute("select p,u,y,b,g from links"))


def replay(original, delta, inventory):
    """Single writer. A replay is successful only for the authorized exact post-image."""
    if original & delta or any((b, g, y) not in inventory for p, u, y, b, g in delta):
        raise ValueError("Duplicate or out-of-universe link")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "analysis.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""create table links(p integer,u text,y integer,b integer,g text,
                    primary key(p,u,y,b,g)) strict, without rowid""")
            db.executemany("insert into links values(?,?,?,?,?)", sorted(original))
        backup = path.read_bytes()
        before = stamp(path)

        def apply(expected, after=None):
            current = stamp(path)
            if current == after:
                return "retry"
            if current != expected:
                raise ConflictError
            with closing(sqlite3.connect(path)) as db, db:
                db.executemany("insert into links values(?,?,?,?,?)", sorted(delta))
            return "written"

        def undo(expected):
            if stamp(path) != expected:
                raise ConflictError
            restore = path.with_suffix(".restore")
            restore.write_bytes(backup)
            os.replace(restore, path)

        def rejected(fn):
            prior = stamp(path)
            try:
                fn()
            except ConflictError:
                if stamp(path) == prior:
                    return
            raise AssertionError("Version conflict not protected")

        rejected(lambda: apply("stale"))
        apply(before)
        after = stamp(path)
        observed = reopen(path)
        if (
            observed != original | delta
            or apply(before, after) != "retry"
            or reopen(path) != observed
        ):
            raise AssertionError("Lost, duplicated or unrelated link")
        undo(after)
        if stamp(path) != before or reopen(path) != original:
            raise AssertionError("Recovery mismatch")
        apply(before)
        if reopen(path) != observed:
            raise AssertionError("Rebuilt view differs")
        # A newer, unrelated editing session owns this image. Refuse stale undo.
        refreshed = stamp(path)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("create table analyst_note(note text)")
            db.execute("insert into analyst_note values('later work')")
        rejected(lambda: undo(refreshed))
        rejected(lambda: apply(before, after))
        return observed, {
            "initial": before,
            "written": after,
            "inserts": len(delta),
            "readback": True,
            "retry": True,
            "stale_rejected": True,
            "byte_recovery": True,
            "rebuild": True,
            "later_edit_protected": True,
        }
