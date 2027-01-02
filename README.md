# DataForge

DataForge's sole mission is to advance the frontier of autonomous tabular data repair.
Today it can detect suspect cells, propose replacements, and automatically apply some
repairs when a declared rule determines the value. It holds other proposals for review
and journals each write so it can be checked and reversed. A value can satisfy a
constraint and still be wrong for the record.
[How we choose product work](PRODUCT.md#product-decisions)
· [Documentation](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/docs/)
· [Public Playground](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/playground/)
· [Quickstart](docs/docs/quickstart.md)

## Before you start

**Python requirement.** Requires `Python >=3.11,<3.13`. On Windows
machines where a newer Python (such as 3.14) is the default on `PATH`, create your
virtual environment explicitly with `py -3.12 -m venv .venv`.

PyPI normalizes hyphens and underscores; the unqualified `dataforge` project name on
PyPI belongs to unrelated software. Check installed versions with
`python -m pip show dataforge-07 dataforge-07-dbt dataforge-07-mcp`.

| Distribution (PyPI / CLI) | Version & status | Command / notes |
| --- | --- | --- |
| `dataforge-07` (`dataforge_07`) | **0.1.6** published on PyPI | Installs `dataforge` import & CLI (`dataforge15` is a legacy staging alias) |
| `dataforge-07-mcp` (`dataforge_07_mcp`) | **0.1.4** published on PyPI | `dataforge-mcp`; check installed version before enabling writes |
| `dataforge-07-dbt` (`dataforge_07_dbt`) | **0.1.2** published on PyPI | `dataforge-dbt` (DuckDB adapter) |
| `dataforge-07-evals` (`dataforge_07_evals`) | **0.1.0** published on PyPI | `dataforge-evals` (mock eval harness) |
| `dataforge-07-agent-patterns` | **0.1.0** published on PyPI | Library only (no console script) |
| `dataforge-reporting-engine` | **0.1.0.dev0** experimental | `reporting-engine`, `reporting-service` (source only, not on PyPI) |

Install verification and wheel hashes live in
[docs/evidence/pypi/publish_report.json](docs/evidence/pypi/publish_report.json) and
[0.1.4 PyPI verification](docs/evidence/pypi/dataforge_07-pypi-0.1.4-verification.json).
Older PyPI `0.1.0` releases carry specific write cautions: see
[archived 0.1.0 guidance](docs/releases/archive-2026.md#before-enabling-writes-in-pypi-010),
[MCP 0.1.0 caution](dataforge-mcp/README.md#before-enabling-writes-in-010), and
[dbt 0.1.0 caution](packages/dataforge-dbt/README.md#before-enabling-writes-in-010).

Core `0.1.6` adds optional `--routes` planning and standing dispatch enrollment
(requires the `standing` extra for signed synthetic dispatch examples). Core `0.1.5`
added experimental paired evidence selection. Core `0.1.4` fixes `dataforge --version`
reporting (the public `0.1.3` wheel can report `0.1.2`).

## Quickstart (< 5 minutes)

Follow the full step-by-step walkthrough in [docs/docs/quickstart.md](docs/docs/quickstart.md).
The bundled demo works from any install with no local files:

```bash
python -m pip install dataforge_07
dataforge quickstart
```

From a source checkout, use Python 3.12 (`python3.12` on Linux/macOS, `py -3.12` on Windows):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

DataForge writes **nothing by default**. A mined constraint or an unconstrained `string`
schema confers no authority to mutate a table — only a discriminating premise **you**
declare can authorize a write labelled `proven` (checkable against the stated
premise, not a claim that the value is true in the world):

```bash
# 1. Schema-less / weak `str` schema -> detects issues, writes 0 cells
dataforge profile dataforge/fixtures/hospital_10rows.csv --schema dataforge/fixtures/hospital_schema.yaml
dataforge repair dataforge/fixtures/hospital_10rows.csv --schema dataforge/fixtures/hospital_schema.yaml --dry-run

# 2. Declared premise (`state -> city`) -> a proven, premise-checkable repair in dry-run (0 disk writes)
dataforge repair dataforge/fixtures/premised_fd_10rows.csv --schema dataforge/fixtures/premised_fd_10rows.schema.yaml --dry-run

# 3. Draft your own starter schema (every column starts as `string`, authorizing nothing)
dataforge schema init data.csv
```

To inspect inferred constraints without granting write authority, export a review
artifact (`dataforge profile dataforge/fixtures/hospital_10rows.csv --constraints-out constraints.json`),
review it (`dataforge constraints review constraints.json`), or keep repairs limited to
declared dependencies (`--fd-detection declared`).

On a copy of a CSV, `--apply` writes a hash-chained journal and immutable source snapshot
before mutating; verify and reverse with `dataforge audit <txn-id>` and
`dataforge revert <txn-id>` (add `--search-root` when running from another directory).
For dry-run checks in CI, measuring plant-based write exposure locally (counts and
digests only — no cell values leave your machine), or labelling a sample:

```bash
dataforge watch dataforge/fixtures/hospital_10rows.csv --schema dataforge/fixtures/hospital_schema.yaml --once --json
dataforge bench --methods random,heuristic --datasets hospital,flights --seeds 3 --seed-list 0,1,2
```

For installed end-to-end journey verification (including `--plant-all` red checks), run `python -I docs/operator/journeys.py`. Note: `calibrate`, `measure-on-my-table`, and `release` remain **deferred** in [docs/operator/support.json](docs/operator/support.json) — do not operate them as qualified workflows (`dataforge measure-on-my-table`, `dataforge calibrate`, `dataforge release`).

## Find the right page

| Mode | Purpose | Start here |
| --- | --- | --- |
| **Learn** (Tutorials) | First working repair in under 5 minutes | [Quickstart](docs/docs/quickstart.md) · [Offline repair walkthrough](docs/operator/README.md#one-repair-from-start-to-finish) |
| **Do** (How-to) | Complete an operational task or recovery | [3 a.m. Recovery Card](docs/operator/README.md#3-am-recovery-card-read-do) · [Choose operator & approval](docs/operator/README.md#authorize-exactly-one-kind-of-effect) · [Azure deploy & rollback](playground/web/DEPLOY.md) · [Report a vulnerability](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Agent skill](.agents/skills/dataforge-verify/SKILL.md) |
| **Look up** (Reference) | Exact status, commands, tools & contracts | [Support matrix](docs/operator/support.json) · [CLI & module reference](docs/docs/reference.md) · [Detectors](docs/docs/detectors.md) · [MCP tools](dataforge-mcp/README.md#tools) · [dbt DuckDB](packages/dataforge-dbt/README.md#apply-an-approved-duckdb-batch) · [Attestation spec](specs/SPEC_repair_attestation.md) · [Changelog](CHANGELOG.md) |
| **Understand why** (Explanation) | Mission, tradeoffs, evidence & history | [Product decisions](PRODUCT.md#product-decisions) · [Flagship focus & gate](PRODUCT.md#12-flagship-focus-and-pre-registered-frontier-gate-2026-12-31) · [Architecture](ARCHITECTURE.md) · [Thesis history (2026)](docs/trust/thesis-history-2026.md) · [Allowlist evidence](docs/trust/bypass-allowlist-evidence.md) · [Decision log](DECISIONS.md) · [Threat model](THREAT_MODEL.md) · [Archive 2026](docs/releases/archive-2026.md) |

## CLI workflows at a glance

Check [docs/operator/support.json](docs/operator/support.json) for the authoritative
qualification status of each command and edition on a given revision.

| Status | Commands | Role |
| --- | --- | --- |
| **Qualified** | `dataforge repair`, `dataforge verify-apply`, `dataforge audit`, `dataforge revert` | Declared-premise repair, independent fix gating, journal audit, byte-checked revert |
| **Qualified** (exact batch) | `dataforge approve-batch`, `dataforge apply-batch`, `dataforge batch-status`, `dataforge undo-batch` | All-or-nothing operator-approved CSV/DuckDB edits ([details below](#approve-an-exact-batch-in-011)) |
| **Qualified** (demo) | `dataforge watch`, `dataforge quickstart`, `dataforge bench` | Polling, bundled demo, benchmark runner (`python -I docs/operator/journeys.py`) |
| **Experimental** (inspection) | `dataforge profile`, `dataforge schema`, `dataforge constraints`, `dataforge attest` | Profiling, draft schemas, pending constraint review, attestation verification (`dataforge attest verify`) |
| **Experimental** (invoice — flagship) | `dataforge reconcile-csv`, `dataforge verify-invoice-report` | Authorized USD invoice reconciliation ([spec](specs/SPEC_invoice_reconciliation.md), [evidence v2](specs/SPEC_invoice_evidence_v2.md), [pilot kit](docs/operator/invoice_pilot_kit.md), [guarded rules](specs/SPEC_guarded_repair_rules.md)) and report checks ([spec](specs/SPEC_invoice_report.md)) |
| **Experimental** (dispatch/report) | `dataforge investigate`, `dataforge evidence`, `dataforge report` | Signed synthetic dispatch evidence ([v1](docs/operator/README.md#dispatch-evidence-v1), [v2](docs/operator/README.md#investigate-partial-dispatch-evidence), [`--routes`](docs/operator/README.md#carry-experience-to-a-fresh-export)) and versioned reports ([guide](docs/operator/README.md#recurring-reports)) |
| **Deferred** (do not operate) | `dataforge measure-on-my-table`, `dataforge calibrate`, `dataforge release` | Local plant test, advisory calibration, maintainer release utilities |

**Twelve issue families** span the additive ensemble — eleven from default detectors,
plus opt-in `semantic_domain_violation` (requires a fetched, hash-verified constraint
artifact). **Two may auto-apply**: `fd_violation` and `missing_value`, and only from a
declared functional dependency. The other nine default families — `type_mismatch`,
`decimal_shift`, `format_violation`, `categorical_normalization`, `outlier`,
`duplicate_row`, `date_transposition`, `entity_consensus`, `time_format_cruft` — plus
opt-in `semantic_domain_violation`, surface findings for review and are withheld from
auto-apply (`decimal_shift` and `type_mismatch` were removed on measurement; see
[docs/trust/bypass-allowlist-evidence.md](docs/trust/bypass-allowlist-evidence.md)).

**Verification layer.** Use `dataforge verify-apply` (or `dataforge.verify_and_apply`
with `VerifyAndApplyRequest` and `ExternalFix`) for independent caller-supplied edits.
Exit `1` on a valid dry-run receipt means nothing was applied; inspect
`suggested_fixes` and safety escalations before authorizing `--apply`. See
[archived verification details](docs/releases/archive-2026.md#verification-layer-gate-any-fix-source).

**Warehouse boundary.** DuckDB is the local conformance backend via
`warehouse://duckdb?...` (`--dry-run` or `--apply` with stable row identity and revert).
Snowflake, BigQuery, and Databricks are dry-run-only boundaries until credentialed
apply/revert conformance gates pass; Airbyte and Databricks adapter packages are not
shipped.

## Approve an exact batch in 0.1.1

Use exact approval when several edits must land together. The data owner chooses every
replacement; DataForge verifies target path, `source_sha256`, and `old_value` before
committing or holding the entire set.

```json
{
  "backend": "csv",
  "target": "/absolute/path/invoices.csv",
  "source_sha256": "<64 hex digits from the reviewed file>",
  "edits": [
    {"row": 0, "column": "amount", "old_value": "100", "new_value": "90"}
  ]
}
```

```bash
dataforge approve-batch plan.json --state-root ./operator-state
dataforge apply-batch <approved-digest> --state-root ./operator-state
dataforge undo-batch <approved-digest> --state-root ./operator-state
```

Keep `--state-root` private and separate from agent data roots; stop external writers
during apply/undo and leave `.dataforge/locks` guard files in place. If interrupted,
inspect `dataforge batch-status <approved-digest> --state-root ./operator-state` and
follow [3 a.m. Recovery Card](docs/operator/README.md#3-am-recovery-card-read-do) (and [When a write stops](docs/operator/README.md#when-a-write-stops)). For DuckDB,
set `"backend": "duckdb"` with `key_column`/`key_value` (single relation, non-NULL
values). See [MCP approved batch](dataforge-mcp/README.md#execute-an-approved-batch),
[dbt DuckDB batch](packages/dataforge-dbt/README.md#apply-an-approved-duckdb-batch), and
[full batch notes](docs/releases/archive-2026.md#approve-an-exact-batch-in-011).

## Playground and MCP

Deploy DataForge services only in the project's existing Azure account and subscription;
follow [playground/web/DEPLOY.md](playground/web/DEPLOY.md).

- **Playground (`playground/web/`, `playground/api/`):** Served on Azure Container Apps
  at the [public Playground](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/playground/)
  (docs at [/docs/](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/docs/)).
  Does not persist uploads, use browser storage, or mutate uploaded files; downloads
  local positional CSV batch plans for CLI approval.
- **MCP (`dataforge-mcp/`):** Install `dataforge_07_mcp` (`dataforge-mcp serve`). Source
  is `0.1.4`, published on PyPI (run `52986198168`; prior `0.1.3` continuity in `docs/evidence/pypi/dataforge_07_mcp-0.1.3-backfill.json`). Check exposed
  [tools](dataforge-mcp/README.md#tools) and keep `--enable-apply` off for review.
  Read [SKILL.md](.agents/skills/dataforge-verify/SKILL.md) for tool safety limits.
- **Model demo (`playground-model/`):** Historical Gradio demo for the smoke-test
  `DataForge-0.5B-SFT` checkpoint; not a production model claim.

## Coverage: what DataForge can and cannot safely fix

Detection and Correction are reported separately (`PRODUCT.md` §5). Every dataset below
is non-headline; read the linked trust reports before citing any figure:

| Corpus | Detection | Correction (proposal stage) | Correction (shipped write path) |
| --- | --- | --- | --- |
| Hospital (tripwire tier, injected `x` errors) | Per-detector cells in [cell-level-detection-result.md](docs/trust/cell-level-detection-result.md) | **0.8352** F1 snapshot (includes removed detectors; not comparable to baselines; `anchor-truth` drift logged in `Q-08`) | **0.0000** default (100-cell cap); **0.4599** F1 only with `--confirm-escalations` |
| Flights (diagnostic tier) | Per-detector cells in [cell-level-detection-result.md](docs/trust/cell-level-detection-result.md) | Snapshot in [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) (`anchor-truth` drift logged in `Q-08`) | **0.0000** (zero declared/mined FD writes) |

- **Hospital (injected single-character `x` errors, tripwire tier):** Proposal-stage
  correction F1 is **0.8352** (includes removed detectors; not reproducible by
  `dataforge bench --quick` and **not** protocol-comparable with published baselines).
  End-to-end through the shipped write path with a declared premise, `dataforge repair`
  scores **0.0000** by default (100-cell volume cap discards the batch silently) and
  **0.4599** F1 (precision **1.0000**, 152 of 509 errors, zero corruptions; verified
  only with `--confirm-escalations` — do **not** quote without that flag). See
  [docs/trust/fd-repair-yield-mechanism.md](docs/trust/fd-repair-yield-mechanism.md)
  and [docs/trust/declared-premise-capability.md](docs/trust/declared-premise-capability.md).
- **Flights (contested labels, diagnostic tier):** Deterministic correction F1 is
  **0.0000**; see [specs/SPEC_abstention_scoring.md](specs/SPEC_abstention_scoring.md).
- **Real errors (detection only):** Precision swings by more than an order of magnitude
  across corpora; see
  [docs/trust/real-error-detection-result.md](docs/trust/real-error-detection-result.md),
  [docs/trust/frequency-dependence-correction.md](docs/trust/frequency-dependence-correction.md),
  and [docs/trust/cell-level-detection-result.md](docs/trust/cell-level-detection-result.md).
- **Optional LLM corrector (`dataforge repair --allow-llm`):** Propose-not-apply by
  default. No error class has earned auto-apply on measured data; see
  [docs/trust/corrector-queue-contamination.md](docs/trust/corrector-queue-contamination.md)
  and [docs/selective-repair-calibration.md](docs/selective-repair-calibration.md).
- **Not claimed yet:** warehouse-native or external adapter packages; credentialed
  Snowflake/BigQuery/Databricks apply or revert conformance; autonomous repair in the
  playground or model demo.
- **Not claimed yet:** design-partner or customer validation evidence.
- **Not claimed yet:** a production-quality trained model family.

Archived Week 9 SFT, Week 12 GRPO, and detailed calibration/coverage essays moved
verbatim to [docs/releases/archive-2026.md](docs/releases/archive-2026.md); the excised
training subsystem lives frozen in [archive/README.md](archive/README.md).

<!-- BENCH:START -->
Generated from `eval/results/agent_comparison.json` (schema `dataforge_benchmark_run_v2`, seeds `0, 1, 2`, git `6280b643b9b4`, dirty `true`).

| Method | Precision | Recall | F1 | Avg Steps | Quota Units | GPU Hours |
| --- | --- | --- | --- | --- | --- | --- |
| heuristic | 0.3949 | 0.4430 | 0.4176 | 291.00 | 0.0000 | 0.0000 |
| random | 0.0057 | 0.0004 | 0.0008 | 125.50 | 0.0000 | 0.0000 |

See `BENCHMARK_REPORT.md` for per-dataset tables, error bars, and citation-only SOTA rows.

Dataset bytes are pinned to BigDaMa/raha revision `7be1334b8c7bbdac3f47ef514fb3e1e8c5fc181c` for hospital, flights; dirty/clean SHA-256s are recorded in the JSON metadata.
<!-- BENCH:END -->

## Local checks and CI

Follow [CONTRIBUTING.md](CONTRIBUTING.md). On constrained laptops, run **only**
targeted checks on changed files; offload full test suites, coverage, mutation gates,
wheel/container builds, and `backend-gate` to GitHub Actions (`.github/workflows/`):

```bash
# Lightweight local checks on changed files only
ruff check path/to/file.py
mypy --strict path/to/file.py
pytest tests/unit/test_example.py::test_case -q
python scripts/ci/docs_truth.py --check
python scripts/ci/benchmark_truth.py --check
python scripts/ci/claim_coverage.py --check
```

Release commands (run on hosted CI or when specifically verifying a release;
`dataforge release full-vision --json` is expected to fail while
design-partner evidence is not met and full model-family evidence remains incomplete):

```bash
dataforge release doctor --core --json
dataforge release gate --json
dataforge release full-vision --json
```

See [docs/docs/release.md](docs/docs/release.md) and
[THREAT_MODEL.md](THREAT_MODEL.md) for supply-chain, security, and evidence gates.

## Optional LLM environment variables

Default deterministic repair, verification, journaling, and attestation are fully
offline. Optional LLM paths read from a gitignored root `.env` (full template and USD
spend caps in [.env.example](.env.example); Azure setup in
[docs/azure-teacher-setup.md](docs/azure-teacher-setup.md)):

- **Selection & spend guard:** `DATAFORGE_LLM_PROVIDER`, `DATAFORGE_MAX_USD`,
  `DATAFORGE_STRICT_SPEND_CAP` (plus per-provider `DATAFORGE_*_MAX_USD`)
- **Azure OpenAI:** `AZURE_API_KEY`, `AZURE_OPENAI_ENDPOINT`,
  `DATAFORGE_AZURE_MODEL` (deployment name), `DATAFORGE_AZURE_MAX_TOKENS`
- **Other providers:** `GROQ_API_KEY`, `GEMINI_API_KEY`, `CEREBRAS_API_KEY`,
  `ANTHROPIC_API_KEY`, `XAI_API_KEY`, `AWS_BEARER_TOKEN_BEDROCK` (`AWS_REGION`),
  `DATAFORGE_OLLAMA_BASE_URL` / `DATAFORGE_OLLAMA_MODEL` (local), `HF_TOKEN`

## When DataForge is the wrong tool

Do not use DataForge for streaming data, very large warehouse tables under strict
low-latency SLAs, regulated workflows where every fix must be human-authored, or teams
already well served by maintained Great Expectations/dbt suites.

## Repository Docs

- [AGENTS.md](AGENTS.md) · [CLAUDE.md](CLAUDE.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
- [PRODUCT.md](PRODUCT.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [DECISIONS.md](DECISIONS.md)
- [SECURITY.md](SECURITY.md) · [THREAT_MODEL.md](THREAT_MODEL.md) · [CHANGELOG.md](CHANGELOG.md)
- [docs/evidence/ledger.json](docs/evidence/ledger.json) · [specs/SPEC_TEMPLATE.md](specs/SPEC_TEMPLATE.md)

## License

Apache-2.0. See [LICENSE](LICENSE).
