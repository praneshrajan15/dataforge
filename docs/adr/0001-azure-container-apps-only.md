# ADR 0001: Single-Origin Azure Container Apps as Sole Live Deployment Target

- **Status**: Accepted
- **Date**: 2026-12-10 (initial single-origin cutover: 2026-08-18)
- **Supersedes**: `DECISIONS.md` entries dated `2026-04-21`, `2026-04-27`, and `2026-06-03`
- **Source commits**: `f50c275` (2026-08-18), `e2a0f8e` (2026-12-03), `5ca239e` (2026-12-03), `8b323c9` (2026-12-10)
- **Source files**: `playground/web/DEPLOY.md`, `.github/workflows/playground-container.yml`, `AGENTS.md`, `pyproject.toml`, `wrangler.toml` (retired)

## Decision

Serve the DataForge Playground backend, React frontend, and hosted documentation
from a **single origin** on the existing **Azure Container Apps** deployment
(`rg-dataforge-playground` / `dataforge-playground`), using branch-scoped identity
for image publication. The existing Azure account and subscription are the **only**
authorized hosting target. Cloudflare Workers Static Assets and Hugging Face Docker
Spaces are retired as live playground hosts.

## Context / Alternatives

- In `f50c275` (2026-08-18), investigating an expired experimental Azure
  subscription revealed that the frontend build default (`sync_runtime_config.mjs`)
  had baked a dead Azure hostname into code while Cloudflare Workers and a
  Hugging Face Space served traffic. The committed hostname was removed so the
  client calls the origin that served the page, and the FastAPI container began
  serving the SPA under `/playground`:
  - Eliminates cross-host CORS allowlist drift between two providers.
  - Simplifies CSP to `connect-src 'self'` instead of referencing `https://*.hf.space`.
  - Uses an allowlist `.dockerignore` scoped to the Playground Dockerfile (bringing
    build context down from 4.017 GiB and measured image size to 596 MB against a
    600 MB target in `f50c275`).
- In `e2a0f8e` and `5ca239e` (2026-12-03), image publication moved to branch-scoped
  identity, `playground/web/DEPLOY.md` was streamlined, and public docs switched to
  the Azure Playground link.
- In `8b323c9` (2026-12-10), repository documentation recorded the existing Azure
  subscription as the sole deployment target.
- **Note on hostname transition**: `f50c275` originally deployed to
  `dataforge-playground.grayflower-1f6e0578.eastus2.azurecontainerapps.io`, whereas
  current `pyproject.toml` and `README.md` link
  `dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io`. The
  business/subscription reason for the environment ID change is not recorded in
  the inspected commit messages (*owner confirmation pending*).
- **Alternatives**: Two-host Cloudflare Workers + HF Docker Space (retired),
  Railway ($5/month credit cap noted in `DECISIONS.md` 2026-04-21), Render (512 MB
  RAM limit noted in `DECISIONS.md` 2026-04-21). Additional Azure billing, budget,
  or subscription-governance constraints are *owner confirmation pending*.

## Consequences

- `playground/web/DEPLOY.md` is the canonical operational runbook for Playground
  deployment and rollback.
- `wrangler.toml` remains historical only (stale `grayflower-1f6e0578` FQDN
  scrubbed on 2026-12-31). `dataforge-mcp/pyproject.toml`, side-package
  `pyproject.toml` files, and `scripts/ci/readme_truth.py` were updated on
  2026-12-31 to remove `workers.dev`/Cloudflare guidance; residual code defaults
  in `dataforge/release/doctor.py` and `scripts/playground/*` remain separate
  code-PR follow-ups.
- `THREAT_MODEL.md` and `ARCHITECTURE.md` now describe Azure Container Apps as the
  live host (Azure RBAC, secret rotation, and egress controls remain *owner/security
  review pending*).
- Data repair, test fixtures, and transaction undo remain local and do not require
  deployment.

## Revisit Trigger

Revisit only if the owner explicitly authorizes a new hosting account/subscription,
Azure Container Apps availability or pricing forces migration, or an independent
multi-host architecture is required by a qualified product contract.
