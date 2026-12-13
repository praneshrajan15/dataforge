"""End-to-end enrollment, shadow, recovery and pause through real API and PG roles."""

import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from dataforge.reports.contract import Hold
from dataforge.reports.receiver import Reader, Receiver, Release
from dataforge.reports.runner import Runner, read_inputs
from dataforge.reports.stage import digest
from dataforge.reports.worker import Worker
from tests.reports.reference import expected
from tests.reports.test_publication import CASE, Bucket
from tests.reports.test_service import site  # noqa: F401


def test_worker(site, tmp_path, monkeypatch):  # noqa: F811
    client, post, token, p = site
    monkeypatch.setenv("DATAFORGE_IMPORT_DSN", os.environ["REPORT_TEST_DSN"])
    monkeypatch.setenv("DATAFORGE_READ_DSN", os.environ["REPORT_READ_DSN"])
    policy, body, source = read_inputs(CASE)
    policy = policy.model_copy(update={"feed": "worker"})
    settings = client.get("/api/session").json()
    binding = {
        "account": "example",
        "container": "feed",
        "name": "weekly.csv",
        "client_id": str(uuid4()),
        "permit": {
            "policy": digest(policy.model_dump_json().encode()),
            "source": digest(source),
            "issued": digest(body),
            "predecessor": "v1",
            "amend": True,
            "recover": True,
            "expires": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
        "coordinator": {
            "scope": p[:-1],
            "origin": "https://control.example.org",
            "audience": settings["audience"],
            "client": str(uuid4()),
        },
    }
    (tmp_path / "binding.json").write_text(json.dumps(binding))
    (tmp_path / "contract.json").write_text(policy.model_dump_json())
    (tmp_path / "issued.csv").write_bytes(body)
    (tmp_path / "source.csv").write_bytes(source)
    Receiver(os.environ["REPORT_TEST_DSN"]).promote(Release("worker", "v1", "seed", None, body))
    reader = Reader(os.environ["REPORT_READ_DSN"])
    bucket = Bucket(body)
    bucket.fail = False
    monkeypatch.setattr(Runner, "_binding", lambda self: bucket)
    runner = Runner(tmp_path)
    local = runner.connect()

    def route(request):
        assert request.url.host == "control.example.org"
        assert all(k not in request.content for k in (b"weekly", b"period", b"204000", b"source"))
        result = client.post(
            request.url.path,
            content=request.content,
            headers={
                "authorization": request.headers["authorization"],
                "content-type": "application/json",
            },
        )
        return httpx.Response(result.status_code, content=result.content)

    worker = Worker(
        runner,
        token=lambda: token("Runner")["Authorization"].split()[1],
        transport=httpx.MockTransport(route),
    )
    post("pause", payload={"paused": False}).raise_for_status()

    def dispatch(action):
        post(
            p + "request", "Editor", {"action": action, "request": str(uuid4())}
        ).raise_for_status()
        return worker.once()

    assert dispatch("verify") == "shadow"
    assert dispatch("reconcile") == "held"
    assert len(bucket.versions) == 1
    runner.activate(local["identity"])
    with pytest.raises(Hold):
        runner.run()
    assert dispatch("reconcile") == "delivered"
    assert reader.read("worker").matches("v2", expected(CASE, "revised"))
    assert dispatch("verify") == "delivered"
    assert worker.once() == "idle"
    post("pause", payload={"paused": True}).raise_for_status()
    with pytest.raises(httpx.HTTPStatusError):
        runner.run(recover=True, authorized=worker.authorized)
    assert len(bucket.versions) == 2
    post("pause", payload={"paused": False}).raise_for_status()
    assert runner.run(recover=True, authorized=worker.authorized) == "recovered"
    assert dispatch("verify") == "recovered"
    assert reader.read("worker").matches("v3", expected(CASE, "issued"))
    (tmp_path / "source.csv").write_bytes(source + b"\n")
    assert not runner.enabled()
    with pytest.raises(Hold):
        worker.once()
