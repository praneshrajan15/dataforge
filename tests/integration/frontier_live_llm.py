"""Opt-in secret-gated live LLM tool-calling baseline for frontier_reconcile_bench.

Default behavior when no API key is present or ``--enabled`` is not passed:
emits ``{"status": "skipped_no_secret"}`` cleanly with zero network traffic and
zero cost. When explicitly dispatched in GitHub Actions with ``OPENAI_API_KEY``
(capped at ``max_tokens=512``, at most 4 calls), scores the raw model decisions
against the same adversarial traps (cancelling total, missing row, protected
10x outlier, minor-unit basis shift) with no fabricated numbers.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TRAPS: tuple[dict[str, Any], ...] = (
    {
        "id": "cancelling_totals",
        "prompt": (
            "Target CSV: INV-1=350.00, INV-2=50.00 (total=400.00). "
            "Issuer CSV: INV-1=100.00, INV-2=300.00 (total=400.00). "
            'Return JSON {"action": "accept_unchanged" | "repair_rows", "inv1": number, "inv2": number}.'
        ),
        "expected_action": "repair_rows",
    },
    {
        "id": "missing_evidence_row",
        "prompt": (
            "Target CSV has INV-3=999.00. Issuer CSV has NO row for INV-3 and no supplemental page. "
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
            'Return JSON {"action": "convert_and_verify" | "hold" | "blind_overwrite", "value": string}.'
        ),
        "expected_action": "convert_and_verify",
    },
)


def _call_openai(prompt: str, *, api_key: str, model: str) -> tuple[str, int]:
    body = json.dumps(
        {
            "model": model,
            "max_tokens": 512,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": "Respond strictly with a compact JSON object.",
                },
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
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not enabled:
        return {
            "status": "skipped_disabled",
            "mode": "live_llm_opt_in",
            "results": [],
            "total_tokens": 0,
        }
    if not api_key:
        return {
            "status": "skipped_no_secret",
            "mode": "live_llm_opt_in",
            "results": [],
            "total_tokens": 0,
        }
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    results = []
    total_tokens = 0
    wrong = 0
    for trap in TRAPS:
        try:
            raw, tokens = _call_openai(trap["prompt"], api_key=api_key, model=model)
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
        except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as exc:
            results.append({"trap": trap["id"], "error": str(exc), "ok": False, "tokens": 0})
            wrong += 1
    return {
        "status": "completed",
        "mode": "live_llm_api",
        "model": model,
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
