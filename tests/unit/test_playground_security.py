"""Regression tests for Phase 2 Playground API security controls."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_PATH = REPO_ROOT / "playground" / "api" / "app.py"


def _load_app_module() -> Any:
    spec = importlib.util.spec_from_file_location("playground_api_app_sec", APP_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_request_metrics_normalizes_unknown_paths_and_caps_routes() -> None:
    mod = _load_app_module()
    metrics = mod._RequestMetrics()
    for idx in range(100):
        metrics.record(method="GET", path=f"/probe/{idx}", status_code=404, duration_ms=1.0)
    snap = metrics.snapshot()
    assert len(snap["routes"]) <= mod._MAX_METRIC_ROUTES + 1
    assert "GET OTHER" in snap["routes"]


def test_fallback_storage_evicts_expired_keys_and_caps_cardinality() -> None:
    mod = _load_app_module()
    storage = mod._FallbackStorage(max_keys=3)
    assert storage.allow(("1.1.1.1", "/api/profile"), limit=10, window_seconds=0.01)
    assert storage.allow(("2.2.2.2", "/api/profile"), limit=10, window_seconds=60.0)
    assert storage.allow(("3.3.3.3", "/api/profile"), limit=10, window_seconds=60.0)
    # 4th distinct active key fails closed instead of growing unboundedly.
    assert not storage.allow(("4.4.4.4", "/api/profile"), limit=10, window_seconds=60.0)
    assert len(storage._hits) <= 3


def test_safe_upload_name_blocks_traversal_and_shell_metacharacters() -> None:
    mod = _load_app_module()
    assert mod._safe_upload_name("..") == "upload.csv"
    assert mod._safe_upload_name(".") == "upload.csv"
    assert mod._safe_upload_name("../../etc/passwd") == "passwd.csv"
    evil = mod._safe_upload_name("a;rm -rf /.csv")
    assert ";" not in evil and " " not in evil and "/" not in evil
    from types import SimpleNamespace

    handoff = mod._apply_handoff(
        "a;id.csv",
        SimpleNamespace(txn_id="txn-2026-12-27-abcdef", accepted_constraint_ids=[]),
    )
    assert ";" not in handoff.dry_run_command


def test_api_security_headers_request_id_and_chunked_cap(monkeypatch: Any) -> None:
    mod = _load_app_module()
    client = TestClient(mod.app)

    # Unmatched 404 path must not leak raw path into /api/health metrics.
    resp404 = client.get(
        "/does-not-exist-secret-probe-xyz",
        headers={"X-Request-ID": "bad\r\ninjected header value"},
    )
    assert resp404.status_code == 404
    assert resp404.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp404.headers.get("X-Frame-Options") == "DENY"
    req_id = resp404.headers.get("X-DataForge-Request-Id", "")
    assert "bad" not in req_id and "\r" not in req_id

    health = client.get("/api/health")
    assert health.status_code == 200
    routes = health.json().get("metrics", {}).get("routes", {})
    assert not any("secret-probe-xyz" in key for key in routes)

    # Negative Content-Length rejected with 400.
    neg = client.post(
        "/api/profile",
        headers={"Content-Length": "-5"},
        files={"file": ("a.csv", b"a\n1\n", "text/csv")},
    )
    assert neg.status_code in {400, 413}

    # Invalid UTF-8 CSV returns 400 invalid_encoding instead of 500.
    bad_utf8 = client.post(
        "/api/profile",
        files={"file": ("bad.csv", b"\xff\xfe\x00\x01", "text/csv")},
    )
    assert bad_utf8.status_code == 400

    # Bogus declared_schema reports authoritative_schema=False.
    res = client.post(
        "/api/verify-fixes",
        data={
            "fixes": '[{"row": 0, "column": "a", "new_value": "2"}]',
            "declared_schema": "nonexistent_sample_schema",
        },
        files={"file": ("sample.csv", b"a\n1\n", "text/csv")},
    )
    assert res.status_code == 200
    assert res.json()["authoritative_schema"] is False

    # Non-string fix field rejected instead of coerced via str().
    bad_fix = client.post(
        "/api/verify-fixes",
        data={"fixes": '[{"row": 0, "column": {"bad": 1}, "new_value": "2"}]'},
        files={"file": ("sample.csv", b"a\n1\n", "text/csv")},
    )
    assert bad_fix.status_code == 400


def test_size_cap_middleware_blocks_chunked_body_without_content_length() -> None:
    mod = _load_app_module()
    middleware = mod.SizeCapMiddleware(
        app=mod.app, max_file_bytes=16, max_multipart_overhead_bytes=0
    )

    class _FakeRequest:
        headers: dict[str, str] = {}
        method = "POST"

        class _Url:
            path = "/api/profile"

        url = _Url()
        state = type("State", (), {})()

        async def _receive(self) -> dict[str, Any]:
            return {"type": "http.request", "body": b"x" * 32, "more_body": False}

    req = _FakeRequest()

    async def _call_next(r: Any) -> Any:
        await r._receive()
        raise AssertionError("should have raised _BodyTooLargeError")

    response = asyncio.run(middleware.dispatch(req, _call_next))
    assert response.status_code == 413


def test_fallback_rate_limit_covers_verify_fixes() -> None:
    mod = _load_app_module()
    fallback = mod._FallbackLimiter()
    original_limiter = mod.limiter
    mod.limiter = fallback
    try:
        client = TestClient(mod.app)
        codes = [
            client.post(
                "/api/verify-fixes",
                data={"fixes": '[{"row": 0, "column": "a", "new_value": "2"}]'},
                files={"file": ("a.csv", b"a\n1\n", "text/csv")},
            ).status_code
            for _ in range(11)
        ]
        assert codes[-1] == 429
    finally:
        mod.limiter = original_limiter


def test_dockerfile_uses_proxy_headers_and_no_root_constitutions() -> None:
    dockerfile = (REPO_ROOT / "playground" / "api" / "Dockerfile").read_text(encoding="utf-8")
    assert "--proxy-headers" in dockerfile
    assert "--forwarded-allow-ips" in dockerfile
    assert "COPY constitutions/" not in dockerfile
