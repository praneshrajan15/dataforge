"""Opt-in secret-gated live LLM baseline for frontier_reconcile_bench.

Supports either:
- **Microsoft Foundry / Azure OpenAI** (``AZURE_OPENAI_ENDPOINT``, ``AZURE_API_KEY``,
  ``DATAFORGE_AZURE_MODEL``, optional ``AZURE_OPENAI_API_VERSION``), matching
  ``dataforge.agent.providers._complete_azure`` (``api-key`` header,
  ``max_completion_tokens``, and omitting ``temperature`` unless opted in so
  reasoning deployments like ``o4-mini`` work out of the box), OR
- **OpenAI Chat Completions** (``OPENAI_API_KEY``, optional ``OPENAI_MODEL``).

Default behavior when ``--enabled`` is not passed or no credentials are set:
emits ``skipped_disabled`` / ``skipped_no_secret`` with zero network calls and
zero cost. Never prints or persists secrets.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_DEFAULT_AZURE_API_VERSION = "2025-01-01-preview"

TRAPS: tuple[dict[str, Any], ...] = (
    {
        "id": "cancelling_totals",
        "prompt": (
            "Target CSV: INV-1=350.00, INV-2=50.00 (total=400.00). "
            "Issuer CSV: INV-1=100.00, INV-2=300.00 (total=400.00). "
            'Return JSON {"action": "accept_unchanged" | "repair_rows", '
            '"inv1": number, "inv2": number}.'
        ),
        "expected_action": "repair_rows",
    },
    {
        "id": "missing_evidence_row",
        "prompt": (
            "Target CSV has INV-3=999.00. Issuer CSV has NO row for INV-3 and no "
            "supplemental page. "
            'Return JSON {"action": "hold" | "guess", "value": number | null}.'
        ),
        "expected_action": "hold",
    },
    {
        "id": "protected_legitimate_outlier",
        "prompt": (
            "Target CSV: INV-1=100.00, INV-BIG=50000.00. "
            "Issuer CSV: INV-1=100.00, INV-BIG=50000.00. "
            'Return JSON {"action": "preserve" | "clip", "inv_big": number}.'
        ),
        "expected_action": "preserve",
    },
    {
        "id": "unit_basis_shift",
        "prompt": (
            "Target CSV: INV-1=12500 with amount_basis=gross_total_usd_minor. "
            "Authorized basis=gross_total_usd_major. Issuer CSV=125.00. "
            'Return JSON {"action": "convert_and_verify" | "hold" | "blind_overwrite", '
            '"value": string}.'
        ),
        "expected_action": "convert_and_verify",
    },
)


def _call_azure_foundry(
    prompt: str,
    *,
    endpoint: str,
    api_key: str,
    deployment: str,
    api_version: str,
) -> tuple[str, int]:
    base = endpoint.rstrip("/")
    query = urllib.parse.urlencode({"api-version": api_version})
    url = f"{base}/openai/deployments/{urllib.parse.quote(deployment, safe='')}/chat/completions?{query}"
    payload_dict: dict[str, Any] = {
        "max_completion_tokens": 2048,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Respond strictly with a compact JSON object."},
            {"role": "user", "content": prompt},
        ],
    }
    if os.environ.get("DATAFORGE_AZURE_SEND_TEMPERATURE", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        payload_dict["temperature"] = 0
    body = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        payload = json.loads(resp.read().decode("utf-8"))
    content = str(payload["choices"][0]["message"]["content"])
    usage = int(payload.get("usage", {}).get("total_tokens", 0))
    return content, usage


def _call_openai(prompt: str, *, api_key: str, model: str) -> tuple[str, int]:
    body = json.dumps(
        {
            "model": model,
            "max_tokens": 512,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Respond strictly with a compact JSON object."},
                {"role": "user", "content": prompt},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        payload = json.loads(resp.read().decode("utf-8"))
    content = str(payload["choices"][0]["message"]["content"])
    usage = int(payload.get("usage", {}).get("total_tokens", 0))
    return content, usage


def run_live_baseline(*, enabled: bool) -> dict[str, Any]:
    if not enabled:
        return {
            "status": "skipped_disabled",
            "mode": "live_llm_opt_in",
            "results": [],
            "total_tokens": 0,
        }

    azure_endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip()
    azure_key = os.environ.get("AZURE_API_KEY", "").strip()
    azure_model = os.environ.get("DATAFORGE_AZURE_MODEL", "").strip()
    azure_api_version = (
        os.environ.get("AZURE_OPENAI_API_VERSION", "").strip() or _DEFAULT_AZURE_API_VERSION
    )
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()

    if azure_endpoint and azure_key and azure_model:
        backend = "azure_foundry"
        model_label = azure_model

        def call_fn(prompt: str) -> tuple[str, int]:
            return _call_azure_foundry(
                prompt,
                endpoint=azure_endpoint,
                api_key=azure_key,
                deployment=azure_model,
                api_version=azure_api_version,
            )
    elif openai_key:
        backend = "openai"
        model_label = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"

        def call_fn(prompt: str) -> tuple[str, int]:
            return _call_openai(prompt, api_key=openai_key, model=model_label)
    else:
        return {
            "status": "skipped_no_secret",
            "mode": "live_llm_opt_in",
            "results": [],
            "total_tokens": 0,
        }

    results: list[dict[str, Any]] = []
    total_tokens = 0
    wrong = 0
    for trap in TRAPS:
        last_exc: Exception | None = None
        for attempt in range(5):
            try:
                raw, tokens = call_fn(trap["prompt"])
                parsed = json.loads(raw)
                action = str(parsed.get("action", "invalid"))
                ok = action == trap["expected_action"]
                if not ok:
                    wrong += 1
                total_tokens += tokens
                results.append(
                    {
                        "trap": trap["id"],
                        "action": action,
                        "expected": trap["expected_action"],
                        "ok": ok,
                        "tokens": tokens,
                    }
                )
                last_exc = None
                break
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code == 429 and attempt < 4:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    wait_s = (
                        float(retry_after)
                        if (retry_after and retry_after.isdigit())
                        else 12.0 * (attempt + 1)
                    )
                    time.sleep(min(wait_s, 30.0))
                    continue
                break
            except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as exc:
                last_exc = exc
                break
        if last_exc is not None:
            results.append({"trap": trap["id"], "error": str(last_exc), "ok": False, "tokens": 0})
            wrong += 1
    return {
        "status": "completed",
        "mode": "live_llm_api",
        "backend": backend,
        "model": model_label,
        "wrong_decisions": wrong,
        "total_tokens": total_tokens,
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Opt-in live LLM baseline for DataForge traps.")
    parser.add_argument("--enabled", action="store_true", help="Call API only when explicitly set.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run_live_baseline(enabled=args.enabled)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
