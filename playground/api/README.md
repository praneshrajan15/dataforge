---
title: DataForge Playground
emoji: 📊
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
license: apache-2.0
short_description: Profile CSVs and dry-run safe repairs.
---

# DataForge Playground API

This API serves stateless CSV profiling and dry-run repair. The Playground,
API and docs share one Azure Container App in the existing Azure account.
[Azure deployment runbook](https://github.com/praneshrajan15/dataforge/blob/main/playground/web/DEPLOY.md)

The playground lets you inspect one step toward autonomous data repair. A
dry run shows what DataForge proposes for the sample. The operator can then
evaluate that proposal against an authoritative record before authorizing a
write in the receiving workflow.
[Product mission](https://github.com/praneshrajan15/Dataforge/blob/main/PRODUCT.md)

## What It Does

- Profile: detects type mismatches, decimal shifts, and functional dependency
  violations.
- Repair dry run: proposes fixes through SafetyFilter -> SMTVerifier and
  returns an ephemeral transaction receipt without persisting user data.
- Samples: serves small deterministic CSV examples for the static frontend.

## What It Does Not Do

- It does not persist uploaded files.
- It does not use cookies or analytics for file contents.
- It does not call an LLM by default.
- It does not perform autonomous production repair.

## Run Locally

```bash
python -m pip install -e ".[dev]"
pip install -r playground/api/requirements.txt
uvicorn playground.api.app:app --reload --port 7860
```

## Source

- Main repository: `github.com/Praneshrajan15/data-quality-env`
- Spec: `specs/SPEC_playground.md`
- License: Apache-2.0
