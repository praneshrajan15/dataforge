"""Optional customer-side witness for a rolled-back runner. No source data leaves the runner."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from .contract import Hold


@dataclass(frozen=True)
class Checkpoints:
    dsn: str
    stream: UUID

    def latest(self) -> str | None:
        import psycopg

        with psycopg.connect(self.dsn, connect_timeout=5) as db:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL statement_timeout='5s'")
            row = db.execute(
                "SELECT checksum FROM report.checkpoint WHERE stream=%s ORDER BY position DESC LIMIT 1",
                (self.stream,),
            ).fetchone()
            return str(row[0]) if row else None

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Prevent two healthy followers of the same stream from working concurrently."""
        import psycopg

        with psycopg.connect(self.dsn, autocommit=True, connect_timeout=5) as db:
            if db.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s,1))", (str(self.stream),)
            ).fetchone() != (True,):
                raise Hold("Another follower owns this stream")
            yield

    def append(self, previous: str | None, checksum: str) -> None:
        """Only the exact successor of the current checkpoint can be committed."""
        import psycopg

        try:
            with psycopg.connect(self.dsn, connect_timeout=5) as db:
                db.execute("SET LOCAL statement_timeout='5s'")
                row = db.execute(
                    """WITH last AS (
                         SELECT position,checksum FROM report.checkpoint WHERE stream=%s
                         ORDER BY position DESC LIMIT 1
                       )
                       INSERT INTO report.checkpoint(stream,position,parent,checksum)
                       SELECT %s,COALESCE((SELECT position FROM last),0)+1,%s,%s
                       WHERE (SELECT checksum FROM last) IS NOT DISTINCT FROM %s::text
                       RETURNING position""",
                    (self.stream, self.stream, previous, checksum, previous),
                ).fetchone()
                if not row:
                    raise Hold("Subscriber checkpoint has advanced")
        except psycopg.errors.UniqueViolation as exc:
            raise Hold("Conflicting checkpoint or repeated history") from exc
