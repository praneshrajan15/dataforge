"""The API schedules fresh editions without receiving the evidence or granting local writes."""

import json
import os
from datetime import date
from uuid import UUID, uuid4

import httpx
import pytest
from typer.testing import CliRunner

from dataforge.cli.report import report_app
from dataforge.reports.contract import Hold
from dataforge.reports.runner import Coordination
from dataforge.reports.worker import Worker
from tests.reports.test_continuous import Publisher, move_week
from tests.reports.test_service import site  # noqa: F401


def test_service_follows_without_operator_requests(site, tmp_path, monkeypatch):  # noqa: F811
    import psycopg

    client, post, token, _ = site
    scope, app, runner = uuid4(), uuid4(), uuid4()
    cfg = Coordination(
        scope=scope,
        origin="https://control.example.org",
        audience=UUID(client.get("/api/session").json()["audience"]),
        client=app,
    )
    s = Publisher(tmp_path, monkeypatch, coordinator=cfg)
    (tmp_path / "recurring.json").write_text(
        s.grant.model_copy(update={"share_progress": True}).model_dump_json()
    )
    binding = {
        "runner": str(runner),
        "client": str(app),
        "scope": str(scope),
        "alias": "scheduled",
        "automatic": True,
    }
    assert post("enroll", payload=binding).status_code == 422
    post("enroll", payload={**binding, "cadence": 60}).raise_for_status()
    post("pause", payload={"paused": False}).raise_for_status()

    def route(request):
        assert all(
            name not in request.content
            for name in (b"204000", b"mean4", b"basis", b"facts", s.feed.encode())
        )
        reply = client.post(
            request.url.path,
            content=request.content,
            headers={
                "authorization": request.headers["authorization"],
                "content-type": "application/json",
            },
        )
        return httpx.Response(reply.status_code, content=reply.content)

    def tick():
        local = s.runner()
        return Worker(
            local,
            token=lambda: token("Runner", oid=str(runner), azp=str(app))["Authorization"].split()[
                1
            ],
            transport=httpx.MockTransport(route),
        ).once()

    def due():
        with psycopg.connect(os.environ["REPORT_CONTROL_DSN"]) as db:
            db.execute(
                "UPDATE coordination.task SET finished=clock_timestamp()-interval '61 seconds' WHERE scope=%s AND result IS NOT NULL",
                (scope,),
            )

    preview = s.runner().connect()
    assert tick() == "shadow" and len(s.store.versions) == 1
    s.runner().activate(preview["identity"])
    with pytest.raises(Hold):
        s.runner().run()
    due()
    assert tick() == "delivered"
    assert tick() == "idle"
    s.refresh(move_week(s.issued))
    s.send(2, s.first, period=date(2026, 9, 19), facts=move_week(s.source.encode()).decode())
    due()
    post("pause", "Steward", {"paused": True}).raise_for_status()
    with pytest.raises(httpx.HTTPStatusError):
        tick()
    assert s.store.current().version == "v3"
    post("pause", payload={"paused": False}).raise_for_status()
    assert tick() == "delivered"
    assert s.reader.read(s.feed).rows["mean4", "2026-09-19"] == 204000
    due()
    assert tick() == "delivered"
    status = client.get("/api/status", headers=token("Observer")).json()
    detail = next(v for v in status["feeds"] if v["scope"] == str(scope))
    assert detail["automatic"] and detail["progress"]["sequence"] == 2
    assert detail["progress"]["remaining"] == 38 and not detail["stale"]
    assert status["events"][0]["action"] == "verified_again"
    assert not any(e["action"] == "reconcile" for e in status["events"])
    post(str(scope) + "/revoke", "Steward").raise_for_status()
    with pytest.raises(httpx.HTTPStatusError):
        tick()


def test_installed_commands_follow(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    s = Publisher(tmp_path, monkeypatch)
    with pytest.raises(Hold, match="disclosure"):
        s.runner().progress()
    cli = CliRunner()

    def invoke(command, *args):
        result = cli.invoke(report_app, [command, str(tmp_path), *args])
        assert result.exit_code == 0, result.output
        return json.loads(result.output)

    preview = invoke("connect")
    assert invoke("follow", "--once")["state"] == "shadow"
    assert invoke("activate", "--confirm", preview["identity"])["mode"] == "active"
    assert invoke("follow", "--once")["state"] == "delivered"
    second = s.send(2, s.first, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    assert invoke("follow", "--once")["state"] == "delivered"
    assert invoke("inspect")["latest"]["packet"] == second
    assert invoke("recover", "--confirm", second)["state"] == "recovered"
    assert invoke("verify")["state"] == "recovered"
    assert invoke("disconnect")["mode"] == "disconnected"
    assert cli.invoke(report_app, ["follow", str(tmp_path), "--once"]).exit_code == 2
