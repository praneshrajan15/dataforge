"""Atomic import of complete, authorized editions and ordinary PostgreSQL readback."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

Key = tuple[str, str]


class ConflictError(RuntimeError):
    """The current edition or earlier use of this operation prevents promotion."""


@dataclass(frozen=True)
class Release:
    """One immutable payload with an expected consumer predecessor."""

    feed: str
    version: str
    operation: str
    predecessor: str | None
    body: bytes
    before_commit: Callable[[], None] | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Observation:
    """What a new session using the normal consumer role can actually see."""

    version: str | None
    rows: dict[Key, int]

    def matches(self, version: str, expected: dict[Key, int]) -> bool:
        """Check identity, full population and all measures together."""
        return bool(expected) and self.version == version and self.rows == expected


def parse(body: bytes, *, signed: bool = False) -> dict[Key, int]:
    """Require a nonempty canonical three-column report with unique, dated keys."""
    if len(body) > 8_388_608:
        raise ValueError("Report exceeds byte limit")
    records = csv.reader(io.StringIO(body.decode("utf8"), newline=""), strict=True)
    if next(records, None) != ["series", "period", "value"]:
        raise ValueError("Expected series,period,value")
    rows: dict[Key, int] = {}
    for series, period, value in records:
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", series)
            or date.fromisoformat(period).isoformat() != period
        ):
            raise ValueError("Invalid series or period")
        if len(rows) >= 10000 or (series, period) in rows:
            raise ValueError("Duplicate key or row limit exceeded")
        if not re.fullmatch(r"0|-?[1-9][0-9]{0,17}", value) or (
            not signed and value.startswith("-")
        ):
            raise ValueError("Expected a canonical integer")
        rows[series, period] = int(value)
    if not rows:
        raise ValueError("Empty release")
    return rows


class Receiver:
    """Separately operated reference subscriber with an append-only edition history."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def committed(self, item: Release) -> bool:
        """Inspect the exact committed operation without attempting another import."""
        import psycopg

        with psycopg.connect(self._dsn) as db:
            db.execute("SET TRANSACTION READ ONLY")
            return db.execute(
                """SELECT operation,predecessor,digest FROM report.imports
                JOIN report.head USING(feed,edition) WHERE feed=%s AND edition=%s""",
                (item.feed, item.version),
            ).fetchone() == (
                item.operation,
                item.predecessor,
                hashlib.sha256(item.body).hexdigest(),
            )

    def promote(self, item: Release) -> bool:
        """Return False only for an exact repeat still at the head."""
        import psycopg

        rows = parse(item.body)
        if not all([item.feed, item.version, item.operation]) or item.version == item.predecessor:
            raise ConflictError("Missing or conflicting identity")
        digest = hashlib.sha256(item.body).hexdigest()
        with psycopg.connect(self._dsn) as conn, conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='5s'")
            cur.execute("SET LOCAL statement_timeout='30s'")
            cur.execute("SET LOCAL idle_in_transaction_session_timeout='45s'")
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (item.feed,))
            cur.execute("SELECT edition FROM report.head WHERE feed=%s FOR UPDATE", (item.feed,))
            row = cur.fetchone()
            head = row[0] if row else None
            cur.execute(
                """SELECT edition,operation,predecessor,digest FROM report.imports
                WHERE feed=%s AND (edition=%s OR operation=%s)""",
                (item.feed, item.version, item.operation),
            )
            seen = cur.fetchall()
            if (
                seen == [(item.version, item.operation, item.predecessor, digest)]
                and head == item.version
            ):
                return False
            if seen or head != item.predecessor:
                raise ConflictError("Import is stale or changes prior intent")
            cur.execute(
                "CREATE TEMP TABLE stage(series text,period date,value bigint,PRIMARY KEY(series,period)) ON COMMIT DROP"
            )
            with cur.copy("COPY stage FROM STDIN") as stream:
                for (series, period), value in rows.items():
                    stream.write_row((series, period, value))
            cur.execute("SELECT series,period,value FROM stage")
            if {(s, p.isoformat()): v for s, p, v in cur.fetchall()} != rows:
                raise ConflictError("Staging differs from supplied edition")
            cur.execute(
                """INSERT INTO report.imports(feed,edition,operation,predecessor,digest)
                VALUES(%s,%s,%s,%s,%s)""",
                (item.feed, item.version, item.operation, item.predecessor, digest),
            )
            cur.execute(
                "INSERT INTO report.data SELECT %s,%s,series,period,value FROM stage",
                (item.feed, item.version),
            )
            cur.execute(
                """INSERT INTO report.head VALUES (%s,%s)
                ON CONFLICT(feed) DO UPDATE SET edition=excluded.edition""",
                (item.feed, item.version),
            )
            if item.before_commit is not None:
                item.before_commit()
        return True


class Reader:
    """Access only the consumer view, without the importer's staging state."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def read(self, feed: str) -> Observation:
        """Use a new connection and a single statement snapshot."""
        import psycopg

        with psycopg.connect(self._dsn) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            if conn.execute(
                "SELECT has_table_privilege('report.head','UPDATE') OR has_table_privilege('report.data','INSERT')"
            ).fetchone() != (False,):
                raise ConflictError("Reader must have no publication privileges")
            records = conn.execute(
                "SELECT edition,series,period,value FROM report.current WHERE feed=%s LIMIT 10001",
                (feed,),
            ).fetchall()
        rows = {(r[1], r[2].isoformat()): r[3] for r in records}
        if len(rows) != len(records) or len(rows) > 10000 or len({r[0] for r in records}) > 1:
            raise ConflictError("Invalid consumer population")
        return Observation(records[0][0] if records else None, rows)
