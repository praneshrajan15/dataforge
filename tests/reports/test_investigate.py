"""Only aggregate results and closed tool names can cross the model boundary."""

from pathlib import Path

import httpx
import pytest

from dataforge.reports.contract import Contract
from dataforge.reports.investigate import Endpoint, investigate, summarize

CASE = Path(__file__).parent / "cases" / "weekly"


def packet():
    return summarize(
        Contract.model_validate_json((CASE / "contract.json").read_bytes()),
        (CASE / "issued.csv").read_bytes(),
        (CASE / "source.csv").read_bytes(),
    )


@pytest.mark.parametrize("kind", ["compatible", "azure", "anthropic"])
def test_provider(kind):
    calls = []

    def respond(request):
        assert (
            b"mean4" not in request.content
            and b"2026-09" not in request.content
            and b"204000" not in request.content
        )
        calls.append(request)
        result = (
            '{"tool":"windows"}' if len(calls) == 1 else '{"finding":"overlap","basis":["windows"]}'
        )
        if kind == "anthropic":
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": result}],
                    "usage": {"input_tokens": 120, "output_tokens": 15},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": result}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 15},
            },
        )

    output = investigate(
        packet(),
        Endpoint(
            kind=kind,
            url="https://example.org/api",
            model="demo",
            input_price=0.01,
            output_price=0.01,
            limit=1.0,
        ),
        "key",
        transport=httpx.MockTransport(respond),
    )
    assert output["calls"] == 2
    assert output["findings"] == ["overlap"]


def test_hostile_result():
    config = Endpoint(
        kind="compatible",
        url="https://example.org/v1/chat/completions",
        model="demo",
        input_price=0.01,
        output_price=0.01,
        limit=1.0,
    )

    def response(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"tool":"publish","command":"send data"}'}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 15},
            },
        )

    assert (
        investigate(packet(), config, "key", transport=httpx.MockTransport(response))["status"]
        == "unavailable"
    )
    assert (
        investigate(
            packet(),
            config.model_copy(update={"limit": 0.000001}),
            "key",
            transport=httpx.MockTransport(response),
        )["calls"]
        == 0
    )
    assert investigate(packet(), None, None)["status"] == "disabled"


def test_split_budget_and_permission():
    import json
    from threading import Barrier

    gate = Barrier(3, timeout=10)
    cfg = Endpoint(
        kind="compatible",
        url="https://example.org/v1/chat/completions",
        model="example",
        input_price=0.01,
        output_price=0.01,
        limit=0.15,
    )

    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert not any(v in prompt for v in ("2026-09", "204000", "weekly"))
        if prompt.endswith("Observed {}"):
            gate.wait()
            choice = {"tool": "windows"}
        else:
            choice = {"finding": "overlap", "basis": ["windows"]}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(choice)}}],
                "usage": {"prompt_tokens": 240, "completion_tokens": 20},
            },
        )

    transport = httpx.MockTransport(respond)
    review = investigate(packet(), cfg, "key", transport=transport, multi_review=True)
    assert review["findings"] == ["overlap"]
    assert review["calls"] == 6 and review["estimated_usd"] <= cfg.limit
    blocked = investigate(
        packet(),
        cfg.model_copy(update={"allowed": ("proof",)}),
        "key",
        transport=transport,
        multi_review=True,
    )
    assert blocked["calls"] == 3 and blocked["findings"] == [] and blocked["status"] == "incomplete"
    assert (
        investigate(
            packet(),
            cfg.model_copy(update={"limit": 0.05}),
            "key",
            transport=transport,
            multi_review=True,
        )["calls"]
        == 0
    )
