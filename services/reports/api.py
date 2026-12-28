"""Coordination metadata only. No report data, credentials, tools or command payloads."""

import os
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from .auth import Actor, Identity


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Enrollment(Message):
    scope: UUID
    alias: str = Field(pattern="^[a-z][a-z0-9_]{0,62}$")
    runner: UUID
    client: UUID
    cadence: int | None = Field(default=None, ge=60, le=86400, strict=True)
    automatic: StrictBool = False


class Pause(Message):
    paused: StrictBool


class Task(Message):
    request: UUID
    action: Literal["verify", "reconcile"]


class Token(Message):
    request: UUID
    lease: UUID


class Progress(Message):
    sequence: int = Field(strict=True, ge=0, le=10000)
    remaining: int = Field(strict=True, ge=0, le=1000000)
    releases: int = Field(strict=True, ge=0, le=10000)
    pending: StrictBool
    valid_until: AwareDatetime | None


class Receipt(Token):
    progress: Progress | None = None
    result: Literal[
        "shadow", "delivered", "recovered", "replayed", "unchanged", "drift", "unresolved", "held"
    ]


def event(db, actor: Actor, action: str, scope: UUID | None = None, request: UUID | None = None):
    db.execute(
        """INSERT INTO coordination.event(tenant,actor,action,scope,request)
        VALUES (%s,%s,%s,%s,%s)""",
        (actor.tenant, actor.subject, action, scope, request),
    )


def conflict():
    raise HTTPException(409, "Binding, permission or job changed")


def create(identity: Identity, dsn: str) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    bearer = HTTPBearer()

    def auth(credential: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]) -> Actor:
        return identity.authenticate(credential)

    Principal = Annotated[Actor, Depends(auth)]  # noqa: N806
    humans = ("Report.Admin", "Report.Steward", "Report.Editor", "Report.Observer")

    from queue import Empty, Full, LifoQueue

    max_attempts = max(1, int(os.getenv("REPORT_TASK_MAX_ATTEMPTS", "5")))
    pool_max = max(1, int(os.getenv("REPORT_DB_POOL_SIZE", "8")))
    idle_conns: LifoQueue[Any] = LifoQueue(maxsize=pool_max)

    @contextmanager
    def pooled_connection(*, connect_timeout: int = 5, row_factory: Any = None) -> Iterator:
        conn = None
        if row_factory is dict_row:
            try:
                candidate = idle_conns.get_nowait()
                if not candidate.closed and not candidate.broken:
                    conn = candidate
                else:
                    candidate.close()
            except Empty:
                conn = None
        if conn is None:
            conn = psycopg.connect(dsn, connect_timeout=connect_timeout, row_factory=row_factory)
        discard = False
        try:
            with conn.transaction():
                yield conn
        except Exception:
            discard = True
            raise
        finally:
            if row_factory is not dict_row or discard or conn.closed or conn.broken:
                conn.close()
            else:
                try:
                    idle_conns.put_nowait(conn)
                except Full:
                    conn.close()

    def _canonical_progress(progress: dict[str, Any] | None) -> dict[str, Any] | None:
        if not progress:
            return None
        normalized = dict(progress)
        raw_until = normalized.get("valid_until")
        if isinstance(raw_until, str):
            with suppress(ValueError):
                normalized["valid_until"] = datetime.fromisoformat(
                    raw_until.replace("Z", "+00:00")
                ).astimezone(UTC)
        return normalized

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip()
        if request.url.scheme == "https" or forwarded_proto == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
            "connect-src 'self' https://login.microsoftonline.com; frame-src 'self' https://login.microsoftonline.com"
        )
        return response

    @contextmanager
    def db_for(actor: Actor, *, ready: bool = True) -> Iterator:
        # Serialize pause and revocation with job transitions for this organization.
        try:
            with pooled_connection(connect_timeout=5, row_factory=dict_row) as db:
                db.execute("SET LOCAL statement_timeout = '5s'")
                if not ready and "Report.Admin" in actor.roles:
                    db.execute(
                        "INSERT INTO coordination.org(tenant) VALUES(%s) ON CONFLICT DO NOTHING",
                        (actor.tenant,),
                    )
                org = db.execute(
                    "SELECT paused FROM coordination.org WHERE tenant=%s FOR UPDATE",
                    (actor.tenant,),
                ).fetchone()
                if not org or ready and org["paused"]:
                    conflict()
                yield db
        except psycopg.errors.UniqueViolation:
            conflict()

    def bound(db, actor: Actor, scope: UUID):
        row = db.execute(
            """SELECT runner,client FROM coordination.binding
            WHERE tenant=%s AND scope=%s AND NOT revoked""",
            (actor.tenant, scope),
        ).fetchone()
        if not row or (
            "Report.Runner" in actor.roles
            and (row["runner"], row["client"]) != (actor.subject, actor.client)
        ):
            raise HTTPException(403, "No active binding")

    @app.get("/healthz")
    def health():
        return {"status": "up", "commit": os.getenv("REPORT_COMMIT", "development")}

    @app.get("/readyz")
    def ready():
        try:
            with pooled_connection(connect_timeout=3) as db:
                db.execute("SET LOCAL statement_timeout='2s'")
                db.execute("SELECT tenant,scope,request,progress FROM coordination.task LIMIT 0")
                db.execute("SELECT automatic,cadence FROM coordination.binding LIMIT 0")
                if db.execute("""SELECT current_user='report_control' AND
                    has_column_privilege('coordination.task','progress','UPDATE') AND
                    NOT has_column_privilege('coordination.binding','automatic','UPDATE') AND
                    NOT has_table_privilege('coordination.event','UPDATE')""").fetchone() != (
                    True,
                ):
                    raise HTTPException(503, "Database role unavailable")
        except psycopg.Error as exc:
            raise HTTPException(503, "Database unavailable") from exc
        return {"ready": True}

    @app.get("/api/session")
    def config():
        return {
            "tenant": identity.tenant,
            "browser": identity.browser,
            "audience": identity.audience,
        }

    @app.get("/api/status")
    def status(actor: Principal):
        actor.require(*humans)
        with pooled_connection(connect_timeout=5, row_factory=dict_row) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout = '5s'")
            org = db.execute(
                "SELECT paused FROM coordination.org WHERE tenant=%s", (actor.tenant,)
            ).fetchone()
            feeds = db.execute(
                """SELECT b.scope,b.alias,b.revoked,b.cadence,b.automatic,t.action,t.result,t.queued,t.finished,t.attempts,t.progress,
                (t.progress->>'valid_until')::timestamptz<=clock_timestamp() AS stale,
                t.finished IS NOT NULL AND t.finished + b.cadence * interval '1 second' < clock_timestamp() AS overdue,
                CASE WHEN t.result IS NULL AND t.deadline > clock_timestamp() THEN 'working'
                WHEN t.result IS NULL AND t.lease IS NOT NULL THEN 'interrupted'
                WHEN t.result IS NULL AND t.request IS NOT NULL THEN 'queued' END AS pending
                FROM coordination.binding b LEFT JOIN LATERAL
                (SELECT * FROM coordination.task q WHERE q.tenant=b.tenant AND q.scope=b.scope
                 ORDER BY queued DESC,request DESC LIMIT 1) t ON true
                WHERE b.tenant=%s ORDER BY b.revoked,b.alias""",
                (actor.tenant,),
            ).fetchall()
            events = db.execute(
                """SELECT at,action,scope,request,actor FROM coordination.event
                WHERE tenant=%s ORDER BY at DESC LIMIT 60""",
                (actor.tenant,),
            ).fetchall()
            return {
                "roles": sorted(actor.roles),
                "paused": not org or org["paused"],
                "feeds": feeds,
                "events": events,
            }

    @app.post("/api/enroll")
    def enroll(item: Enrollment, actor: Principal):
        actor.require("Report.Admin")
        if item.automatic and item.cadence is None:
            raise HTTPException(422, "Automatic checks need a cadence")
        with db_for(actor, ready=False) as db:
            db.execute(
                """INSERT INTO coordination.binding(tenant,scope,alias,runner,client,cadence,automatic)
                VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (
                    actor.tenant,
                    item.scope,
                    item.alias,
                    item.runner,
                    item.client,
                    item.cadence,
                    item.automatic,
                ),
            )
            event(db, actor, "enrolled", item.scope)
        return {"enrolled": True}

    @app.post("/api/pause")
    def pause(item: Pause, actor: Principal):
        actor.require("Report.Admin", *(("Report.Steward",) if item.paused else ()))
        with db_for(actor, ready=False) as db:
            db.execute(
                "UPDATE coordination.org SET paused=%s WHERE tenant=%s", (item.paused, actor.tenant)
            )
            if item.paused:
                db.execute(
                    """UPDATE coordination.task SET result='cancelled',finished=clock_timestamp()
                    WHERE tenant=%s AND result IS NULL""",
                    (actor.tenant,),
                )
            event(db, actor, "paused" if item.paused else "resumed")
        return item

    @app.post("/api/{scope}/revoke")
    def revoke(scope: UUID, actor: Principal):
        actor.require("Report.Admin", "Report.Steward")
        with db_for(actor, ready=False) as db:
            bound(db, actor, scope)
            db.execute(
                "UPDATE coordination.binding SET revoked=true WHERE tenant=%s AND scope=%s",
                (actor.tenant, scope),
            )
            db.execute(
                """UPDATE coordination.task SET result='cancelled',finished=clock_timestamp()
                WHERE tenant=%s AND scope=%s AND result IS NULL""",
                (actor.tenant, scope),
            )
            event(db, actor, "revoked", scope)
        return {"revoked": True}

    @app.post("/api/{scope}/request")
    def enqueue(scope: UUID, item: Task, actor: Principal):
        actor.require("Report.Admin", "Report.Steward", "Report.Editor")
        with db_for(actor) as db:
            bound(db, actor, scope)
            existing = db.execute(
                "SELECT scope,action FROM coordination.task WHERE tenant=%s AND request=%s",
                (actor.tenant, item.request),
            ).fetchone()
            if existing:
                if existing != {"scope": scope, "action": item.action}:
                    conflict()
            else:
                db.execute(
                    """INSERT INTO coordination.task(tenant,scope,request,action)
                    VALUES(%s,%s,%s,%s)""",
                    (actor.tenant, scope, item.request, item.action),
                )
                event(db, actor, item.action, scope, item.request)
        return item

    @app.post("/api/{scope}/active")
    def active(scope: UUID, actor: Principal):
        actor.require("Report.Runner")
        with db_for(actor) as db:
            bound(db, actor, scope)
        return {"active": True}

    @app.post("/api/{scope}/claim")
    def claim(scope: UUID, actor: Principal):
        actor.require("Report.Runner")
        with db_for(actor) as db:
            bound(db, actor, scope)
            scheduled = uuid4()
            if db.execute(
                """INSERT INTO coordination.task(tenant,scope,request,action)
                SELECT tenant,scope,%s,CASE WHEN b.automatic THEN 'follow' ELSE 'verify' END FROM coordination.binding b
                WHERE tenant=%s AND scope=%s AND cadence IS NOT NULL AND NOT revoked AND NOT EXISTS (
                  SELECT 1 FROM coordination.task t WHERE t.tenant=b.tenant AND t.scope=b.scope
                  AND (t.finished IS NULL OR t.finished > clock_timestamp()-b.cadence * interval '1 second')
                )""",
                (scheduled, actor.tenant, scope),
            ).rowcount:
                event(db, actor, "scheduled", scope, scheduled)
            poison = db.execute(
                """UPDATE coordination.task SET result='unresolved', finished=clock_timestamp()
                WHERE tenant=%s AND scope=%s AND result IS NULL
                AND deadline IS NOT NULL AND deadline<=clock_timestamp()
                AND attempts>=%s RETURNING request""",
                (actor.tenant, scope, max_attempts),
            ).fetchall()
            for dead in poison:
                event(db, actor, "max_attempts_exceeded", scope, dead["request"])
            request = db.execute(
                """SELECT request FROM coordination.task WHERE tenant=%s AND scope=%s
                AND result IS NULL AND attempts<%s
                AND (deadline IS NULL OR deadline<=clock_timestamp())
                ORDER BY queued,request LIMIT 1 FOR UPDATE SKIP LOCKED""",
                (actor.tenant, scope, max_attempts),
            ).fetchone()
            if not request:
                return None
            row = db.execute(
                """UPDATE coordination.task SET lease=%s,attempts=attempts+1,
                deadline=clock_timestamp()+interval '90 seconds' WHERE tenant=%s AND request=%s
                RETURNING request,lease,action""",
                (uuid4(), actor.tenant, request["request"]),
            ).fetchone()
            event(db, actor, "claimed", scope, request["request"])
            return row

    @app.post("/api/{scope}/renew")
    def renew(scope: UUID, item: Token, actor: Principal):
        actor.require("Report.Runner")
        with db_for(actor) as db:
            bound(db, actor, scope)
            if (
                db.execute(
                    """UPDATE coordination.task SET deadline=clock_timestamp()+interval '90 seconds'
                WHERE tenant=%s AND scope=%s AND request=%s AND lease=%s AND result IS NULL
                AND deadline>clock_timestamp()""",
                    (actor.tenant, scope, item.request, item.lease),
                ).rowcount
                != 1
            ):
                conflict()
        return {"active": True}

    @app.post("/api/{scope}/finish")
    def finish(scope: UUID, item: Receipt, actor: Principal):
        actor.require("Report.Runner")
        with db_for(actor) as db:
            bound(db, actor, scope)
            row = db.execute(
                """SELECT result,progress,deadline>clock_timestamp() AS live FROM coordination.task
                WHERE tenant=%s AND scope=%s AND request=%s AND lease=%s FOR UPDATE""",
                (actor.tenant, scope, item.request, item.lease),
            ).fetchone()
            detail = item.progress.model_dump(mode="json") if item.progress else None
            if not row or (
                row["result"] is not None
                and (row["result"], row["progress"]) != (item.result, detail)
            ):
                conflict()
            if row["result"] is None:
                if not row["live"]:
                    conflict()
                db.execute(
                    """UPDATE coordination.task SET result=%s,progress=%s,finished=clock_timestamp()
                    WHERE tenant=%s AND request=%s""",
                    (item.result, Jsonb(detail) if detail else None, actor.tenant, item.request),
                )
                action = item.result
                if item.result in ("delivered", "replayed", "recovered", "unchanged"):
                    previous = db.execute(
                        """SELECT progress,result FROM coordination.task
                        WHERE tenant=%s AND scope=%s AND request!=%s AND finished IS NOT NULL
                        ORDER BY finished DESC LIMIT 1""",
                        (actor.tenant, scope, item.request),
                    ).fetchone()
                    if (
                        detail
                        and previous
                        and _canonical_progress(previous["progress"]) == _canonical_progress(detail)
                        and previous["result"] == item.result
                    ):
                        action = "verified_again"
                event(db, actor, action, scope, item.request)
        return {"accepted": True}

    public = Path(__file__).with_name("dist")
    if public.is_dir():
        app.mount("/", StaticFiles(directory=public, html=True))
    return app


def factory() -> FastAPI:
    return create(
        Identity(
            UUID(os.environ["REPORT_TENANT"]),
            UUID(os.environ["REPORT_AUDIENCE"]),
            UUID(os.environ["REPORT_BROWSER"]),
        ),
        os.environ["REPORT_CONTROL_DSN"],
    )
