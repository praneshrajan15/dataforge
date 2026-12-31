# ADR 0002: Autonomous Tabular Data Repair as the Sole Product Mission

- **Status**: Accepted
- **Date**: 2026-12-10
- **Source commits**: `835b9e2` (2026-12-10)
- **Source files**: `PRODUCT.md` §1, `AGENTS.md`, `ARCHITECTURE.md`, `CLAUDE.md`, `README.md`, `docs/docs/mission.md`, `specs/SPEC_TEMPLATE.md` (24 files updated in `835b9e2`)

## Decision

Establish **autonomous tabular data repair** as DataForge's sole product mission,
governed by the product decision standard in `PRODUCT.md#product-decisions`.
Surrounding surfaces (Playground, MCP, training notebooks, model demos, and
reporting integrations) must serve or evaluate this mission without redefining it
or creating parallel write semantics.

## Context / Alternatives

- Commit `835b9e2` ("Make frontier autonomous data repair the product mission")
  propagated the mission statement across 24 repository documents, including
  `PRODUCT.md`, `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, `CLAUDE.md`,
  `llms.txt`, `docs/STRATEGY.md`, `docs/docs/mission.md`, and package READMEs.
- Prior framing in the repository spanned the original OpenEnv RL hackathon
  environment (`data_quality_env`, deleted 2026-08-27), model training/demo
  artifacts, and general "data-quality" CLI tooling.
- Detailed commercial or strategic alternatives weighed outside the repository
  are not captured in commit `835b9e2` (*owner confirmation pending*).

## Consequences

- `REWARD_DESIGN.md` is clearly labeled as a historical pre-pivot OpenEnv RL
  design document rather than the active core repair contract.
- Every new surface or change to what someone can delegate, write, or claim must
  apply `PRODUCT.md#product-decisions`.
- Residual wording drift remains in two non-Markdown locations not changed by
  `835b9e2`: `pyproject.toml` (`description = "DataForge: CLI-first data-quality
  detection and reversible repair for tabular data."`) and `dataforge/cli/__init__.py`
  (`help="DataForge - AI-powered data-quality detection and repair."`). Aligning
  those strings is deferred to a code PR.
- Open questions about archival/deletion of pre-pivot directories (`benchmark_results/`,
  `playground-model/`, `documentation/`) are tracked in `specs/QUESTIONS.md` (`Q-06`).

## Revisit Trigger

Revisit only by explicit owner decision updating `PRODUCT.md` §1 and superseding
this ADR.
