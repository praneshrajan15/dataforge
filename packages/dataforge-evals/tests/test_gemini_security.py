"""Security regression tests for GeminiFlashAgent header auth and provider_base errors."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from dataforge_evals.agents.gemini_flash import GeminiFlashAgent
from dataforge_evals.agents.hf_local import resolve_default_model_id
from dataforge_evals.agents.provider_base import ProviderError


def test_gemini_sends_key_in_header_not_url() -> None:
    agent = GeminiFlashAgent(api_key="super-secret-key", model="gemini-2.0-flash")
    assert "super-secret-key" not in agent.endpoint
    assert "?key=" not in agent.endpoint
    assert agent.headers()["x-goog-api-key"] == "super-secret-key"


def test_gemini_rejects_invalid_model_identifier() -> None:
    agent = GeminiFlashAgent(api_key="secret", model="bad/model?foo=1")
    with pytest.raises(ProviderError, match="invalid Gemini model identifier"):
        _ = agent.endpoint


def test_provider_base_handles_request_error_and_bad_json(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = GeminiFlashAgent(api_key="super-secret-key", model="gemini-2.0-flash")

    def _raise_connect(*_args: Any, **_kwargs: Any) -> Any:
        raise httpx.ConnectError("boom super-secret-key")

    monkeypatch.setattr(httpx.Client, "post", _raise_connect)
    with pytest.raises(ProviderError, match="ConnectError") as exc_info:
        agent._post_with_backoff({"contents": []})
    assert "super-secret-key" not in str(exc_info.value)

    class _BadJsonResp:
        status_code = 200
        headers: dict[str, str] = {}

        def json(self) -> Any:
            raise ValueError("not json")

    monkeypatch.setattr(httpx.Client, "post", lambda *_a, **_kw: _BadJsonResp())
    with pytest.raises(ProviderError, match="invalid JSON"):
        agent._post_with_backoff({"contents": []})


def test_hf_local_resolve_default_model_id_does_not_hit_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATAFORGE_EVAL_MODEL", raising=False)
    monkeypatch.setenv("HF_TOKEN", "fake-token-should-not-call-network")
    assert resolve_default_model_id() == "Praneshrajan15/DataForge-0.5B-SFT"
