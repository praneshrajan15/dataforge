---
title: DataForge 0.5B GRPO
sdk: gradio
sdk_version: 6.20.0
app_file: app.py
license: apache-2.0
models:
  - Praneshrajan15/DataForge-0.5B-GRPO
  - Praneshrajan15/DataForge-0.5B-SFT
tags:
  - data-quality
  - tabular-data
  - gradio
  - zerogpu
---

> **HISTORICAL / ARCHIVED.** This Hugging Face Gradio Space is a retired
> research demo retained for archive reference only. Hosted deployment uses
> Azure Container Apps (see
> [`playground/web/DEPLOY.md`](https://github.com/praneshrajan15/dataforge/blob/main/playground/web/DEPLOY.md)).

# DataForge 0.5B (GRPO)

This is the historical Space for the GRPO checkpoint
`Praneshrajan15/DataForge-0.5B-GRPO`. Deploy new DataForge services in the
existing Azure account. [Azure deployment runbook](https://github.com/praneshrajan15/dataforge/blob/main/playground/web/DEPLOY.md)

The Space used one checkpoint for two research surfaces.

1. **Human demo** -- paste a CSV snippet (header row, up to 50 data rows) and run
   **Detect + propose fixes**. The model returns proposed issue/fix rows when it
   can parse the task.
2. **Programmatic agent API** -- the DataForge playground drives this Space one
   GPU round-trip per agent step through a torch-free remote policy.

The checkpoint is research-grade evidence that the DataForge training, merge,
evaluation, and publish path works. Its correction F1 is low; it is **not** a
production quality claim. Safety filtering and SMT verification run on the
caller (the playground API or CLI), never inside this Space.

## Programmatic API

Two stable, version-pinned endpoints (see the "Agent API" accordion in the UI):

- `generate(messages_json, temperature, max_new_tokens) -> completion text`
  where `messages_json` is a JSON array of `{"role", "content"}` chat turns.
  `temperature <= 0` selects greedy decoding; `max_new_tokens` is clamped to a
  fixed cap. Invalid payloads and inference failures surface as a Gradio error
  so remote callers can degrade gracefully.
- `health() -> JSON` reporting the served `model_id` and caps.

## Historical ZeroGPU runtime

The research demo used a Gradio Space with ZeroGPU. Shared GPU capacity
and visitor quotas could delay requests or cause them to fail.

The Space loads model weights from the Hugging Face Hub with `from_pretrained()`
and caches them for the process so multi-step agent loops reuse the weights.
Model weights, generated caches, and user CSV snippets are not committed to this
repository.

## Limitations

- Inputs are capped at 50 rows (demo) and a fixed message/token budget (API).
- The model may emit malformed JSON or propose incorrect fixes.
- Do not use this demo for autonomous production data modification.
- Run real DataForge repairs through the CLI, MCP server, or playground so
  safety, verification, and transaction logging remain in the loop.
