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

    shadow = invoke("simulate")
    assert not (tmp_path / ".runner").exists()
    assert shadow["action"] == "publish_and_import"
    assert shadow["scope"]["total_edits"] == 50
    assert shadow["scope"]["max_edits"] == 6
    assert shadow["scope"]["issuer"] == "eta"
    average = next(e for e in shadow["changes"] if e["key"] == ["mean4", "2026-09-12"])
    assert (average["before"], average["after"]) == (203250, 204000)
    assert len(average["depends_on"]) == 4
    assert ["sa", "2026-09-05"] in average["depends_on"]
    preview = invoke("connect")
    assert preview["identity"] == shadow["identity"]
    assert invoke("follow", "--once")["state"] == "shadow"
    assert invoke("activate", "--confirm", preview["identity"])["mode"] == "active"
    assert invoke("follow", "--once")["state"] == "delivered"
    assert invoke("simulate")["action"] == "verified_again"
    second = s.send(2, s.first, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    preview = invoke("simulate")
    assert len(preview["changes"]) == 2
    assert {e["before"] for e in preview["changes"]} == {198000, 204000}
    assert {e["after"] for e in preview["changes"]} == {199000, 204250}
    assert invoke("inspect")["remaining_edits"] == 44
    assert invoke("follow", "--once")["state"] == "delivered"
    assert invoke("inspect")["latest"]["packet"] == second
    assert invoke("recover", "--confirm", second)["state"] == "recovered"
    assert invoke("recover", "--confirm", second)["state"] == "recovered"
    assert cli.invoke(report_app, ["recover", str(tmp_path), "--confirm", s.first]).exit_code == 2
    assert len(s.store.versions) == 4 and invoke("inspect")["remaining_edits"] == 42
    assert invoke("verify")["state"] == "recovered"
    # Fresh signatures must not turn an explicit reversal into a one-poll reprieve.
    third = s.send(3, second, facts=s.source.replace("2026-09-12,2000", "2026-09-12,3000"))
    review = invoke("simulate")
    assert review["review"] == third
    assert sorted(review["withdrawn"]) == [["mean4", "2026-09-12"], ["sa", "2026-09-12"]]
    assert cli.invoke(report_app, ["follow", str(tmp_path), "--once"]).exit_code == 2
    assert (
        cli.invoke(
            report_app, ["allow-reinstatement", str(tmp_path), "--confirm", second]
        ).exit_code
        == 2
    )
    assert len(s.store.versions) == 4 and invoke("inspect")["pending"] is None
    assert invoke("allow-reinstatement", "--confirm", third)["state"] == "reviewed"
    assert len(s.store.versions) == 4
    assert invoke("follow", "--once")["state"] == "delivered"
    assert invoke("inspect")["remaining_edits"] == 40 and len(s.store.versions) == 5
    assert s.reader.read(s.feed).rows["mean4", "2026-09-12"] == 204250
    assert invoke("disconnect")["mode"] == "disconnected"
    assert cli.invoke(report_app, ["follow", str(tmp_path), "--once"]).exit_code == 2


def test_daemon_survives_outages_and_ambiguous_write(tmp_path, monkeypatch):
    if not os.getenv("REPORT_TEST_DSN"):
        pytest.skip("disposable PostgreSQL only")
    from azure.core.exceptions import ServiceRequestError
    from psycopg import OperationalError

    from dataforge.reports.continuous import Continuous

    s = Publisher(tmp_path, monkeypatch)
    s.enroll()
    ticks = []
    s.store.fail = True

    def backend(_):
        if not ticks:
            raise ServiceRequestError("secret network details")
        if len(ticks) == 1:
            raise OperationalError("secret connection settings")
        return s.store

    def tick(seconds):
        assert seconds == 11
        ticks.append(len(s.store.versions))
        if len(ticks) >= 4:
            (tmp_path / ".runner" / "connected").unlink()

    monkeypatch.setattr(Continuous, "_storage", backend)
    monkeypatch.setattr("dataforge.cli.report.time.sleep", tick)
    result = CliRunner().invoke(report_app, ["follow", str(tmp_path), "--interval", "11"])
    assert result.exit_code == 0 and "secret" not in result.output
    assert [json.loads(v)["state"] for v in result.output.splitlines()] == [
        "unavailable",
        "unavailable",
        "unavailable",
        "delivered",
        "disconnected",
    ]
    assert ticks == [1, 1, 2, 2]
    assert s.reader.read(s.feed).version == "v2" and s.runner().inspect()["remaining_edits"] == 44
