"""A disposable platform implementation with independently durable handoffs."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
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
        action = "arrival" if cmd in {"lost", "crash", "accept", "replay"} else cmd
        self.event("transport", action, [data, result.stdout])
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
               pause: bool = False, interrupt: bool = False, requested: int | None = None) -> bool:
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
                c.execute("UPDATE head SET rev=%s,ticket=%s,delay=%s WHERE id='x'",
                          (rev, ticket, self.time - start))
                if project:
                    self.refresh(c)
                if self.mode == "guarded":
                    reply = self.receiver("fence", json.dumps([rev, ticket, active]))
                    if reply != "ok":
                        raise ValueError(reply)
                if interrupt:
                    c.rollback()
                    self.event("owner", "aborted", [rev, ticket, active])
                    return False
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

    def withdraw(self) -> None:
        """The owner withdraws a failed change. Serialize with all amendment writers."""
        self.event("owner", "withdraw", None)
        if self.mode == "guarded":
            with self.connect() as c:
                row = c.execute(
                    """SELECT rev,nextval('public.ticket'),active
                       FROM head JOIN revisions USING(id,rev) WHERE id='x' FOR UPDATE OF head"""
                ).fetchone()
                if self.receiver("restore", json.dumps(row)) != "ok":
                    raise RuntimeError("Unresolved fence")
                c.execute("UPDATE head SET ticket=%s WHERE id='x'", (row[1],))

    def alignment(self) -> str:
        """Report the actual state of the local staff projection."""
        with self.connect() as c:
            stale = c.execute("SELECT * FROM source_schedule EXCEPT SELECT * FROM staff").fetchone()
        return "stale" if stale else "aligned"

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
            WHERE j.id=v.id AND j.id='x' AND j.eligible AND (
                %s OR j.rev<>v.rev OR NOT v.active OR EXISTS (
                    SELECT 1 FROM attempts a WHERE a.id=j.id AND a.rev=j.rev
                )
            )""", (self.time > 60,)
        ).rowcount
        created = c.execute(
            """INSERT INTO jobs SELECT id,rev,true FROM source_schedule s
               WHERE id='x' AND active AND %s AND NOT EXISTS (
                   SELECT 1 FROM attempts a WHERE a.id=s.id AND a.rev=s.rev
               ) ON CONFLICT DO NOTHING""", (self.time <= 60,)
        ).rowcount
        return bool(updated + retired + created)

    def rebuild(self, event: tuple[str, int] | None = None) -> bool:
        if event is not None:
            # Incoming revision numbers are hints. Always re-read the accepted head.
            if event[0] != "x":
                raise ValueError("Unowned occurrence")
            self.event("inbox", "change", event)
        with self.connect() as c:
            c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE")
            changed = self.refresh(c)
        self.event("projector", "refresh", changed)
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
            if not unsafe and not self.eligible(c, body, claimed=retry):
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
                c.execute("UPDATE jobs SET eligible=false WHERE id='x' AND rev=%s", (fields[1],))
        with self.connect() as c:
            c.execute("SELECT rev FROM head WHERE id='x' FOR UPDATE")
            if not unsafe and not self.eligible(c, body, claimed=True):
                self.event("worker", "revoked", fields)
                return False
            return self.receiver("release", body) == "queued"

    def eligible(self, c: Any, body: str, *, claimed: bool) -> bool:
        if self.time > 60 or body != self.render(c=c):
            return False
        return bool(c.execute(
            """SELECT 1 FROM source_schedule JOIN jobs USING(id,rev)
               LEFT JOIN attempts USING(id,rev)
               WHERE id='x' AND active AND CASE WHEN %s THEN
                   state='unknown' AND body=%s ELSE eligible AND state IS NULL END""",
            (claimed, body),
        ).fetchone())

    def arrive(self, body: str, fault: str = "accept") -> str:
        """Admission is independent of release, including on lost acknowledgment."""
        result = self.receiver(fault, body)
        if result == "accepted":
            self.settle(body, "confirmed" if self.time <= 60 else "late-receipt")
        elif result == "expired":
            self.settle(body, "expired")
        elif result == "refused" and self.render() != body:
            self.settle(body, "retired")
        return result

    def settle(self, body: str, state: str) -> None:
        with self.connect() as c:
            c.execute("UPDATE attempts SET state=%s WHERE body=%s AND state='unknown'", (state, body))
            c.execute("UPDATE jobs SET eligible=false WHERE id='x' AND rev=%s",
                      (json.loads(body)[1],))

    def reconcile(self, body: str) -> str:
        with self.connect() as c:
            attempt = c.execute("SELECT state FROM attempts WHERE body=%s", (body,)).fetchone()
            current = self.eligible(c, body, claimed=True)
        if attempt != ("unknown",) or self.mode == "plain":
            return "unknown"
        status = self.receiver("lookup", body)
        if status == "found":
            self.settle(body, "confirmed")
            return "confirmed" if current else "earlier"
        if status != "absent":
            return "unknown"
        if not current:
            self.settle(body, "expired" if self.time > 60 else "retired")
            return "retired"
        if self.release(body, retry=True) and self.arrive(body) == "accepted":
            return "restored"
        return "unknown"

    def review(self) -> list[str]:
        """Return only concerns supported by local records. No access to capture history."""
        with self.connect() as c:
            rows = c.execute(
                """SELECT h.rev,h.delay,r.active,a.rev,a.state
                   FROM head h JOIN revisions r USING(id,rev)
                   LEFT JOIN attempts a ON h.id=a.id
                   WHERE h.id='x' ORDER BY a.rev"""
            ).fetchall()
        current, delay, active = rows[0][:3]
        flags = ["late amendment"] if delay > 30 else []
        for _, _, _, rev, state in rows:
            if state == "unknown":
                flags.append("unknown attempt")
            if state == "confirmed" and rev != current:
                flags.append("prior admission")
            if state == "late-receipt":
                flags.append("late receipt")
        if active and self.time > 60 and not any(
            r == current and s in {"confirmed", "unknown", "late-receipt"}
            for _, _, _, r, s in rows
        ):
            flags.append("missed reminder")
        return flags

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

    def restart(self) -> Self:
        """Reopen only durable stores. The observer retains a transcript across workers."""
        fresh = type(self).__new__(type(self))
        fresh.db, fresh.mode, fresh.schema = self.db, self.mode, self.schema
        fresh.time, fresh.delay, fresh.trace = self.time, 0, self.trace
        fresh.event("worker", "restart", fresh.visible())
        return fresh

    @staticmethod
    def instants(wall: datetime, region: str) -> list[datetime]:
        """Return the distinct instants which round trip to this local clock reading."""
        zone = ZoneInfo(region)
        candidates = {wall.replace(tzinfo=zone, fold=f).astimezone(UTC) for f in (0, 1)}
        return sorted(t for t in candidates if t.astimezone(zone).replace(tzinfo=None) == wall)

    @classmethod
    def project(cls, stored: datetime, choice: tuple[str, int] | None) -> datetime | None:
        """Here the accepted date is fixed, only the hour and its anchor vary."""
        if not choice:
            return None
        anchor, hour = choice
        region = {"venue": "America/Vancouver", "utc": "UTC"}[anchor]
        values = cls.instants(stored.replace(hour=hour, tzinfo=None), region)
        return values[0] if len(values) == 1 else None

    def civil_cycle(self, choice: tuple[str, int] | None) -> None:
        with self.connect() as c:
            seen = c.execute("SELECT instant FROM civil FOR UPDATE").fetchone()[0]
            target = self.project(seen, choice)
            edits = 0
            if target is not None:
                edits = c.execute("UPDATE civil SET instant=%s WHERE instant<>%s",
                                  (target, target)).rowcount
        with self.connect("staff_reader") as reader:
            actual = reader.execute("SELECT instant FROM civil").fetchone()[0]
            label = actual.astimezone(ZoneInfo("America/Vancouver")).strftime("%H:%M")
            self.event("staff_reader", "civil", [
                choice, seen.isoformat(), target is None, actual.isoformat(), label, edits,
            ])
