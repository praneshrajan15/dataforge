"""Real signed token validation and real job fencing on disposable PostgreSQL."""

import os
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest


@pytest.fixture
def site(monkeypatch):
    if not os.getenv("REPORT_CONTROL_DSN"):
        pytest.skip("disposable PostgreSQL only")
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from fastapi.testclient import TestClient

    from services.reports.api import create
    from services.reports.auth import Identity

    identity = Identity(uuid4(), uuid4(), uuid4())
    signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        identity.keys,
        "get_signing_key_from_jwt",
        lambda token: SimpleNamespace(key=signer.public_key()),
    )
    app = create(identity, os.environ["REPORT_CONTROL_DSN"])
    client = TestClient(app)
    runner, app_id, scope = map(str, (uuid4(), uuid4(), uuid4()))

    def token(role, **extra):
        now = int(time.time())
        claims = {
            "aud": str(identity.audience),
            "iss": identity.issuer,
            "tid": str(identity.tenant),
            "ver": "2.0",
            "exp": now + 300,
            "iat": now,
            "nbf": now,
            "roles": ["Report." + role],
            "azp": str(identity.browser),
            "oid": str(uuid4()),
            "scp": "Reports.Access",
        }
        if role == "Runner":
            claims.pop("scp")
            claims.update(oid=runner, azp=app_id, idtyp="app")
        claims.update(extra)
        return {"Authorization": "Bearer " + jwt.encode(claims, signer, algorithm="RS256")}

    def post(path, role="Admin", payload=None, **extra):
        return client.post("/api/" + path, headers=token(role, **extra), json=payload)

    assert post(
        "enroll", payload={"runner": runner, "client": app_id, "scope": scope, "alias": "claims"}
    ).is_success
    return client, post, token, scope + "/"


def test_authorization(site):
    client, post, token, p = site
    assert client.get("/readyz").is_success
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers=token("Runner")).status_code == 403
    for changes in [
        {"tid": str(uuid4())},
        {"iss": "https://example.org"},
        {"aud": str(uuid4())},
        {"scp": "Other"},
        {"azp": str(uuid4())},
        {"exp": 0},
    ]:
        assert client.get("/api/status", headers=token("Admin", **changes)).status_code == 401
    assert post("pause", "Steward", {"paused": False}).status_code == 403
    assert post(p + "claim", "Admin").status_code == 403
    assert post(p + "claim", "Runner").status_code == 409
    assert post("pause", payload={"paused": False}).is_success
    assert post(p + "claim", "Runner", oid=str(uuid4())).status_code == 403
    assert post(p + "claim", "Runner", azp=str(uuid4())).status_code == 403
    assert post(p + "claim", "Runner", scp="Reports.Access").status_code == 401
    assert (
        post(p + "request", "Editor", {"action": "publish", "request": str(uuid4())}).status_code
        == 422
    )
    assert (
        post(
            p + "request", "Editor", {"action": "verify", "request": str(uuid4()), "path": "secret"}
        ).status_code
        == 422
    )
    assert (
        post(p + "request", "Observer", {"action": "verify", "request": str(uuid4())}).status_code
        == 403
    )
    state = client.get("/api/status", headers=token("Observer")).json()
    assert len(state["feeds"]) == 1


def test_automatic_check_never_schedules_repair(site):
    import psycopg

    client, post, token, _ = site
    runner, app_id, scope = map(str, (uuid4(), uuid4(), uuid4()))
    assert post(
        "enroll",
        payload={
            "runner": runner,
            "client": app_id,
            "scope": scope,
            "alias": "weekly",
            "cadence": 60,
        },
    ).is_success
    post("pause", payload={"paused": False}).raise_for_status()

    def work(action, data=None):
        return post(scope + "/" + action, "Runner", data, oid=runner, azp=app_id).json()

    job = work("claim")
    assert job.pop("action") == "verify"
    assert work("finish", {**job, "result": "drift"})["accepted"]
    assert work("claim") is None
    with psycopg.connect(os.environ["REPORT_CONTROL_DSN"]) as db:
        db.execute(
            "UPDATE coordination.task SET finished=clock_timestamp()-interval '61 seconds' WHERE request=%s",
            (job["request"],),
        )
    feeds = client.get("/api/status", headers=token("Observer")).json()["feeds"]
    assert next(f for f in feeds if f["scope"] == scope)["overdue"]
    assert work("claim")["action"] == "verify"
    assert work("claim") is None


def test_fence(site):
    import psycopg

    client, post, token, p = site
    post("pause", payload={"paused": False}).raise_for_status()
    request = {"action": "reconcile", "request": str(uuid4())}
    for _ in range(2):
        assert post(p + "request", "Editor", request).is_success
    assert post(p + "request", "Editor", {**request, "action": "verify"}).status_code == 409
    first = post(p + "claim", "Runner").json()
    assert first.pop("action") == "reconcile"
    assert post(p + "claim", "Runner").json() is None
    with psycopg.connect(os.environ["REPORT_CONTROL_DSN"]) as db:
        db.execute(
            "UPDATE coordination.task SET deadline=clock_timestamp() WHERE request=%s",
            (request["request"],),
        )
    assert post(p + "renew", "Runner", first).status_code == 409
    next_token = post(p + "claim", "Runner").json()
    assert next_token.pop("action") == "reconcile"
    assert next_token != first
    assert post(p + "finish", "Runner", {**first, "result": "delivered"}).status_code == 409
    assert post(p + "renew", "Runner", next_token).is_success
    for _ in range(2):
        assert post(p + "finish", "Runner", {**next_token, "result": "held"}).is_success
    state = client.get("/api/status", headers=token("Observer")).json()
    assert state["feeds"][0]["attempts"] == 2
    assert [e["action"] for e in state["events"]].count("held") == 1
    assert "lease" not in str(state)
    for stop in ("pause", "revoke"):
        post(
            p + "request", "Editor", {"action": "verify", "request": str(uuid4())}
        ).raise_for_status()
        lease = post(p + "claim", "Runner").json()
        lease.pop("action")
        if stop == "pause":
            post("pause", "Steward", {"paused": True}).raise_for_status()
            post("pause", "Admin", {"paused": False}).raise_for_status()
        else:
            post(p + "revoke", "Steward").raise_for_status()
        assert post(p + "renew", "Runner", lease).status_code in (403, 409)
        assert post(p + "finish", "Runner", {**lease, "result": "delivered"}).status_code in (
            403,
            409,
        )
