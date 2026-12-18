"""Read-only investigator. Reports and credentials never enter a model prompt."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, TypedDict
from urllib.parse import urlsplit

import httpx
from pydantic import Field, TypeAdapter, model_validator

from dataforge.spend import CostCapExceededError, ModelPrice, SpendMeter

from .contract import Contract, Hold, Record, reconcile
from .receiver import parse

Tool = Literal["scope", "windows", "controls", "proof"]


class Endpoint(Record):
    """Locally approved full API endpoint and per-thousand token prices."""

    kind: Literal["azure", "anthropic", "compatible"]
    url: str = Field(max_length=1024)
    model: str = Field(min_length=1, max_length=128)
    input_price: float = Field(ge=0, allow_inf_nan=False)
    output_price: float = Field(ge=0, allow_inf_nan=False)
    limit: float = Field(gt=0, allow_inf_nan=False)
    allowed: tuple[Tool, ...] = ("scope", "windows", "controls", "proof")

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


class Review(TypedDict):
    status: str
    calls: int
    estimated_usd: float
    findings: list[str]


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
) -> Review:
    """Run bounded local tool selection, with no model-provided commands or text returned."""
    if endpoint is None or not key:
        return {"status": "disabled", "calls": 0, "estimated_usd": 0.0, "findings": []}
    if not multi_review:
        return _review(summary, endpoint, key, "investigator", 6, transport)
    # Opt-in experiment only. Split both calls and spend up front so one
    # investigator cannot exhaust the others' budgets during parallel work.
    roles = ("investigator", "counterexample", "dependency")
    share = endpoint.model_copy(update={"limit": endpoint.limit / len(roles)})
    with ThreadPoolExecutor(max_workers=len(roles)) as pool:
        futures = [pool.submit(_review, summary, share, key, role, 2, transport) for role in roles]
        results = [job.result() for job in futures]
    return {
        "status": "complete" if all(r["status"] == "complete" for r in results) else "incomplete",
        "calls": sum(r["calls"] for r in results),
        "estimated_usd": sum(r["estimated_usd"] for r in results),
        "findings": sorted({f for r in results for f in r["findings"]}),
    }


def _review(
    summary: Summary,
    endpoint: Endpoint,
    key: str,
    role: str,
    turns: int,
    transport: httpx.BaseTransport | None,
) -> Review:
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
    focus = {
        "investigator": "Check for an incomplete input or a change requiring investigation.",
        "counterexample": "Look for protected exceptions or an unproved calculation.",
        "dependency": "Look for shared inputs across dependent results.",
    }[role]
    status = "complete"
    calls = 0
    try:
        with client:
            observations: dict[str, dict[str, bool]] = {}
            for _ in range(turns):
                prompt = (
                    "As "
                    + role
                    + " investigate report delivery. "
                    + focus
                    + " Allowed tools "
                    + json.dumps(endpoint.allowed)
                    + ". Return only JSON. Request "
                    '{"tool":"scope"} or choose windows, controls or proof. After observing evidence return '
                    '{"finding":"overlap","basis":["windows"]} or use coverage_gap, preserve_exception, '
                    "check_proof, no_change, review_change. Observed " + json.dumps(observations)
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
                with client.stream(
                    "POST",
                    endpoint.url,
                    headers={**headers, "Accept-Encoding": "identity"},
                    json=payload,
                ) as response:
                    response.raise_for_status()
                    content = bytearray()
                    for chunk in response.iter_bytes():
                        if len(content) + len(chunk) > 65536:
                            raise Hold("Excessive response")
                        content.extend(chunk)
                data = json.loads(content)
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
                choice: Request | Finding = TypeAdapter(Request | Finding).validate_json(text)
                if isinstance(choice, Request):
                    if choice.tool in observations or choice.tool not in endpoint.allowed:
                        raise Hold("Repeated or unauthorized query")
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
