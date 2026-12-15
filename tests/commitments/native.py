"""A disposable platform implementation with independently durable handoffs."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg

HERE = Path(__file__).parent


def records(conn: Any, sql: str) -> list:
    """Materialize a reader result before the transaction closes."""
    return [list(row) for row in conn.execute(sql)]


class Platform:
    """Keep time controlled by the test driver and effects outside producer rollback."""

    def __init__(self, root: Path, mode: str) -> None:
        if os.environ.get("SYNTHETIC_CLUSTER") != "yes" or not os.environ["PGHOST"].startswith("/"):
            raise RuntimeError("Requires disposable Unix-socket cluster")
        root.mkdir(exist_ok=True)
        self.db = root / "capture.sqlite"
        self.mode = mode
        self.schema = "lab_" + uuid4().hex
        self.time = 0
        self.delay = 0
        self.trace: list = []
        self.replayed = False
        with self.connect("fixture") as c:
            c.execute(f"CREATE SCHEMA {self.schema}")
            c.execute(f"GRANT USAGE ON SCHEMA {self.schema} TO staff_reader,scheduler")
            c.execute((HERE / "fixture.sql").read_text())
        self.receiver("release-init", "")

    def connect(self, role: str = "scheduler") -> Any:
        """Use separate connections, including on every ordinary staff read."""
        return psycopg.connect(user=role, dbname="postgres",
                               options=f"-csearch_path={self.schema} -cstatement_timeout=5000")

    def event(self, actor: str, action: str, detail: Any) -> None:
        self.trace.append([len(self.trace), self.time, actor, action, detail])

    def receiver(self, cmd: str, data: str) -> str:
        result = subprocess.run(
            [sys.executable, "-I", str(HERE / "capture.py"), str(self.db),
             self.mode, cmd, str(self.time)],
            input=data, text=True, capture_output=True, check=True, timeout=8,
            env={"LANG": "C.UTF-8"},
        )
        self.event("transport", cmd, [data, result.stdout])
        return result.stdout

    def tick(self, seconds: int) -> None:
        self.time += seconds

    @contextmanager
    def block(self) -> Any:
        """Exercise actual contention with a lock held until the attempt returns."""
        with self.connect() as c:
            c.execute("SELECT 1 FROM head WHERE id='x' FOR UPDATE")
            yield

    def change(self, rev: int, active: bool, minute: int, *, project: bool = True,
               pause: bool = False, requested: int | None = None) -> bool:
        """The owner commits an amendment. A request alone confers no authority."""
        start = self.time if requested is None else requested
        self.event("owner", "request", [rev, active, minute, start])
        try:
            with self.connect() as c:
                c.execute("SET LOCAL lock_timeout='250ms'")
                prior = c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE").fetchone()[0]
                if rev != prior + 1:
                    raise ValueError("Bad predecessor")
                c.execute("DELETE FROM booking_slot WHERE id='x'")
                if active:
                    c.execute("INSERT INTO booking_slot VALUES('x',int4range(%s,%s))",
                              (minute, minute + 30))
                c.execute("INSERT INTO revisions VALUES('x',%s,%s,%s)", (rev, active, minute))
                # A unique ticket is never reused across rollback in this cluster.
                ticket = c.execute("SELECT nextval('public.ticket')").fetchone()[0]
                c.execute("UPDATE head SET rev=%s,ticket=%s WHERE id='x'", (rev, ticket))
                if project:
                    self.refresh(c)
                if self.mode == "guarded":
                    reply = self.receiver("fence", json.dumps([rev, ticket, active]))
                    if reply != "ok":
                        raise ValueError(reply)
        except (psycopg.errors.LockNotAvailable, psycopg.errors.ExclusionViolation) as e:
            self.event("owner", "blocked", type(e).__name__)
            return False
        self.delay = self.time - start
        self.event("owner", "binding", [rev, active, minute, self.delay])
        if self.mode == "guarded" and not pause and not self.activate(rev):
            raise AssertionError("Activation failed")
        return True

    def activate(self, rev: int) -> bool:
        """Reconstruct the activation from the committed head only."""
        with self.connect() as c:
            row = c.execute(
                "SELECT rev,ticket,active FROM head JOIN revisions USING(id,rev) WHERE id='x'"
            ).fetchone()
        if row[0] != rev:
            return False
        return self.receiver("activate", json.dumps(row)) == "ok"

    def recover_gate(self) -> None:
        if self.mode == "guarded":
            with self.connect() as c:
                current = c.execute("SELECT rev FROM head WHERE id='x'").fetchone()[0]
            if not self.activate(current):
                raise AssertionError("No confirmed recovery")

    def refresh(self, c: Any) -> bool:
        """Recompute affected fields from the head and independently owned assignment."""
        updated = c.execute(
            """UPDATE staff s SET rev=v.rev, active=v.active, minute=v.minute, person=v.person
            FROM source_schedule v WHERE s.id=v.id AND s.id='x'
            AND (s.rev,s.active,s.minute,s.person) IS DISTINCT FROM
                (v.rev,v.active,v.minute,v.person)"""
        ).rowcount
        retired = c.execute(
            """UPDATE jobs j SET eligible=false FROM source_schedule v
            WHERE j.id=v.id AND j.id='x' AND j.eligible AND (j.rev<>v.rev OR NOT v.active)"""
        ).rowcount
        created = c.execute(
            """INSERT INTO jobs SELECT id,rev,true FROM source_schedule
               WHERE id='x' AND active ON CONFLICT DO NOTHING"""
        ).rowcount
        return bool(updated + retired + created)

    def rebuild(self, event: str = "refresh") -> bool:
        with self.connect() as c:
            c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE")
            changed = self.refresh(c)
        self.event("projector", event, changed)
        return changed

    def render(self, purpose: str = "remind", c: Any = None) -> str:
        """Use the current business choice rather than an earlier event body."""
        if c is None:
            with self.connect() as fresh:
                return self.render(purpose, fresh)
        rev, minute = c.execute("SELECT rev,minute FROM source_schedule WHERE id='x'").fetchone()
        return json.dumps(["x", rev, "guest", purpose,
                           f"{minute // 60:02}:{minute % 60:02}", "UTC"])

    def release(self, body: str, *, unsafe: bool = False, retry: bool = False) -> bool:
        """Record durable intent first. Recheck under the occurrence lock at handoff."""
        fields = json.loads(body)
        with self.connect() as c:
            c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE")
            if not unsafe and not self.eligible(c, body):
                self.event("worker", "ineligible", fields)
                return False
            if not retry:
                inserted = c.execute(
                    """INSERT INTO attempts VALUES(%s,%s,%s,%s,%s,'unknown')
                       ON CONFLICT DO NOTHING""", (*fields[:4], body)
                ).rowcount
                if not inserted:
                    self.event("worker", "already attempted", fields)
                    return False
        with self.connect() as c:
            c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE")
            if not unsafe and not self.eligible(c, body):
                self.event("worker", "revoked", fields)
                return False
            return self.receiver("release", body) == "queued"

    def eligible(self, c: Any, body: str) -> bool:
        return bool(self.time <= 60 and body == self.render(c=c) and c.execute(
            """SELECT 1 FROM source_schedule JOIN jobs USING(id,rev)
               WHERE id='x' AND active AND eligible"""
        ).fetchone())

    def arrive(self, body: str, fault: str = "accept") -> str:
        """Admission is independent of release, including on lost acknowledgment."""
        result = self.receiver("replay" if self.replayed else fault, body)
        if result == "accepted":
            self.confirm(body)
        return result

    def confirm(self, body: str) -> None:
        with self.connect() as c:
            c.execute("UPDATE attempts SET state='confirmed' WHERE body=%s", (body,))
            c.execute("UPDATE jobs SET eligible=false WHERE id='x' AND rev=%s",
                      (json.loads(body)[1],))

    def reconcile(self, body: str) -> str:
        with self.connect() as c:
            attempt = c.execute("SELECT state FROM attempts WHERE body=%s", (body,)).fetchone()
            current = self.eligible(c, body)
        if attempt != ("unknown",) or self.mode == "plain":
            return "unknown"
        status = self.receiver("lookup", body)
        if status == "found":
            self.confirm(body)
            return "confirmed" if current else "earlier"
        if status != "absent":
            return "unknown"
        if not current:
            return "retired"
        if self.release(body, retry=True) and self.arrive(body) == "accepted":
            return "restored"
        return "unknown"

    def visible(self) -> list:
        with self.connect() as c:
            return [records(c, q) for q in (
                "SELECT * FROM source_schedule ORDER BY id", "SELECT * FROM staff ORDER BY id",
                "SELECT * FROM jobs ORDER BY id,rev", "SELECT * FROM attempts ORDER BY id,rev",
                "SELECT * FROM head ORDER BY id",
            )]

    def direct(self) -> list:
        with self.connect("staff_reader") as c:
            return records(c, "SELECT * FROM source_schedule ORDER BY id")

    def occupy(self) -> None:
        with self.connect("fixture") as c:
            c.execute("INSERT INTO booking_slot VALUES('z','[780,810)')")

    def damage(self) -> None:
        with self.connect("fixture") as c:
            c.execute("UPDATE staff SET minute=780 WHERE id='x'")

    def assign(self, staff: str) -> None:
        with self.connect() as c:
            c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE")
            c.execute("UPDATE assignment SET person=%s WHERE id='x'", (staff,))
            c.execute("UPDATE staff SET person=%s WHERE id='x'", (staff,))

    def rewind_pending(self) -> None:
        """A restored queue has no authority to rewind the operation ledger."""
        with self.connect("fixture") as c:
            c.execute("UPDATE jobs SET eligible=true WHERE id='x'")
        self.replayed = True

    def restart(self) -> None:
        """Discard transient state. All worker connections and capture processes have exited."""
        # Trace belongs to the observer and is never consulted on recovery.
        self.replayed = False
        self.event("worker", "restart", self.visible())

    def intent_pair(self) -> None:
        """Distinguish venue wall time from a fixed instant before changing a projection."""
        start = datetime(2026, 11, 25, 20, tzinfo=UTC)
        zone = ZoneInfo("America/Vancouver")
        with self.connect("fixture") as c:
            c.execute("CREATE TABLE civil(instant timestamptz)")
            c.execute("GRANT SELECT ON civil TO staff_reader")
            c.execute("GRANT SELECT,UPDATE ON civil TO scheduler")
            c.execute("INSERT INTO civil VALUES(%s)", (start,))
        hidden = []
        for anchor, hour, expected in [("venue", 12, 19), ("utc", 20, 20), ("venue", 13, 20)]:
            with self.connect("fixture") as c:
                c.execute("UPDATE civil SET instant=%s", (start,))
            with self.connect() as c:
                seen = c.execute("SELECT instant FROM civil").fetchone()[0]
                hidden.append([seen.isoformat(), self.project(seen, None)])
                target = self.project(seen, (anchor, hour))
                edits = c.execute("UPDATE civil SET instant=%s WHERE instant<>%s",
                                  (target, target)).rowcount
            with self.connect("staff_reader") as reader:
                actual = reader.execute("SELECT instant FROM civil").fetchone()[0]
                assert actual == start.replace(hour=expected)
                assert actual.astimezone(zone).hour == expected - 7
                assert edits == int(expected != 20)
                self.event("staff_reader", "revealed", [anchor, hour, actual.isoformat(), edits])
        assert hidden[0] == hidden[1] == hidden[2] and hidden[0][1] is None
        self.event("projector", "hidden", hidden)

    @staticmethod
    def project(stored: datetime, choice: tuple[str, int] | None) -> datetime | None:
        """Only these unambiguous dates and two explicit anchor types are in scope."""
        if not choice:
            return None
        anchor, hour = choice
        zone = UTC if anchor == "utc" else ZoneInfo("America/Vancouver")
        return stored.replace(hour=hour, tzinfo=zone).astimezone(UTC)
