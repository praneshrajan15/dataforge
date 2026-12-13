"""Read-only investigator. Reports and credentials never enter a model prompt."""

from __future__ import annotations

import json
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field, TypeAdapter, model_validator

from dataforge.spend import CostCapExceededError, ModelPrice, SpendMeter

from .contract import Contract, Hold, Record, reconcile
from .receiver import parse


class Endpoint(Record):
    """Locally approved full API endpoint and per-thousand token prices."""

    kind: Literal["azure", "anthropic", "compatible"]
    url: str = Field(max_length=1024)
    model: str = Field(min_length=1, max_length=128)
    input_price: float = Field(ge=0, allow_inf_nan=False)
    output_price: float = Field(ge=0, allow_inf_nan=False)
    limit: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def secure(self) -> Endpoint:
        parsed = urlsplit(self.url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
        ):
            raise ValueError("Use a pinned HTTPS endpoint without credentials or query")
        return self


class Summary(Record):
    """Closed, coarse observations. No identifiers, values or free text."""

    complete: bool
    shared_inputs: bool
    protected: bool
    changed: bool
    independent: bool


def summarize(contract: Contract, body: bytes, source: bytes) -> Summary:
    """Determine permitted observations locally, independent of model claims."""
    keys = [key for c in contract.roster for key in c.dependencies()]
    complete = set(keys) == set(parse(source, signed=True))
    try:
        plan = reconcile(contract, body, source)
    except Hold:
        independent = changed = False
    else:
        independent = True
        changed = bool(plan.edits)
    return Summary(
        complete=complete,
        shared_inputs=len(set(keys)) != len(keys),
        protected=any(c.rule is None for c in contract.roster),
        changed=changed,
        independent=independent,
    )


Tool = Literal["scope", "windows", "controls", "proof"]


class Request(Record):
    tool: Tool


class Finding(Record):
    finding: Literal[
        "coverage_gap", "overlap", "preserve_exception", "check_proof", "no_change", "review_change"
    ]
    basis: list[Tool] = Field(min_length=1, max_length=4)


def investigate(
    summary: Summary,
    endpoint: Endpoint | None,
    key: str | None,
    *,
    transport: httpx.BaseTransport | None = None,
    multi_review: bool = False,
) -> dict[str, object]:
    """Run bounded local tool selection, with no model-provided commands or text returned."""
    if endpoint is None or not key:
        return {"status": "disabled", "calls": 0, "findings": []}
    from dataforge.agent.providers import _usage_from_anthropic, _usage_from_openai

    price = ModelPrice(
        usd_per_1k_input=endpoint.input_price, usd_per_1k_output=endpoint.output_price
    )
    meter = SpendMeter(
        provider=endpoint.kind,
        model=endpoint.model,
        price=price,
        max_usd=endpoint.limit,
        fail_on_missing_usage=True,
    )
    tools = {
        "scope": {"complete": summary.complete},
        "windows": {"shared_inputs": summary.shared_inputs},
        "controls": {"protected": summary.protected},
        "proof": {"independent": summary.independent, "changed": summary.changed},
    }
    admissible = {
        "coverage_gap": ("scope", not summary.complete),
        "overlap": ("windows", summary.shared_inputs),
        "preserve_exception": ("controls", summary.protected),
        "check_proof": ("proof", not summary.independent),
        "no_change": ("proof", summary.independent and not summary.changed),
        "review_change": ("proof", summary.independent and summary.changed),
    }
    headers = {"Authorization": "Bearer " + key}
    if endpoint.kind == "azure":
        headers = {"api-key": key}
    elif endpoint.kind == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    client = httpx.Client(transport=transport, follow_redirects=False, trust_env=False, timeout=15)
    findings: list[str] = []
    roles = (
        ["investigator", "counterexample", "dependency"] if multi_review else ["investigator"]
    )
    status = "complete"
    calls = 0
    try:
        with client:
            for role in roles:
                observations: dict[str, dict[str, bool]] = {}
                for _ in range(6 // len(roles)):
                    prompt = (
                        "As " + role + " investigate report delivery. Return only JSON. Request "
                        '{"tool":"scope"} or choose windows, controls or proof. After observing evidence return '
                        '{"finding":"overlap","basis":["windows"]} or use coverage_gap, preserve_exception, '
                        "check_proof, no_change, review_change. Observed "
                        + json.dumps(observations)
                    )
                    # Conservative request reservation. The provider remains responsible for its own billing limit.
                    if meter.cumulative_usd + price.usd_for(2048, 256) > endpoint.limit:
                        raise Hold("Insufficient reservation")
                    calls += 1
                    payload = {
                        "model": endpoint.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 256,
                    }
                    response = client.post(endpoint.url, headers=headers, json=payload)
                    response.raise_for_status()
                    if len(response.content) > 65536:
                        raise Hold("Excessive response")
                    data = response.json()
                    if not isinstance(data, dict):
                        raise Hold("Invalid response")
                    if endpoint.kind == "anthropic":
                        usage = _usage_from_anthropic(data)
                        text = data["content"][0]["text"]
                    else:
                        usage = _usage_from_openai(data)
                        text = data["choices"][0]["message"]["content"]
                    if min(usage.prompt_tokens, usage.completion_tokens) <= 0:
                        raise Hold("Missing provider usage")
                    meter.record(
                        prompt_tokens=usage.prompt_tokens,
                        completion_tokens=usage.completion_tokens,
                        usage_present=usage.present,
                    )
                    choice = TypeAdapter(Request | Finding).validate_json(text)
                    if isinstance(choice, Request):
                        if choice.tool in observations:
                            raise Hold("Repeated query")
                        observations[choice.tool] = tools[choice.tool]
                    else:
                        required, valid = admissible[choice.finding]
                        if (
                            not valid
                            or not set(choice.basis) <= observations.keys()
                            or required not in choice.basis
                        ):
                            raise Hold("Unsupported finding")
                        findings.append(choice.finding)
                        break
                else:
                    status = "incomplete"
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        CostCapExceededError,
        OverflowError,
    ):
        status = "unavailable"
    return {
        "status": status,
        "calls": calls,
        "estimated_usd": meter.cumulative_usd,
        "findings": sorted(set(findings)),
    }
