# DataForge Architecture

Last updated 2 January 2027.

Command qualification status lives in
[docs/operator/support.json](docs/operator/support.json). The generated
[CLI reference](docs/docs/reference.md) is derived from that matrix and from
`dataforge/cli/__init__.py`. This document describes the pipeline; it is not
the command catalog.

DataForge's sole goal is to advance the frontier of autonomous tabular data repair.

The separate `standing` extra supports the [offline report worker](specs/SPEC_standing_reports.md).
It uses cryptography for Ed25519 verification, SQLGlot for structural comparison
of a restricted PostgreSQL projection, openpyxl for reading and writing OOXML,
and psycopg for transaction isolation and historical readback. Recalculation
uses the hosted runner's LibreOffice and system UNO interpreter. The worker
imports these libraries on invocation. It has no HTTP or cloud adapter.

The optional `reports` extra uses psycopg 3 for transactional PostgreSQL COPY,
versioned import and a separate read-only consumer connection. Its binary extra
provides libpq for isolated runners. The base CLI requires no PostgreSQL client.
The same extra uses Azure Identity and the Blob SDK for managed identity,
conditional uploads and immutable version reads. Tenacity is required by the
existing inference provider module when the runner opts into model investigation.
The [report recovery reference](docs/report-recovery.md) uses cryptography to
authenticate source observations and binds local decisions to a reviewed release.
Its separate FastAPI service holds coordination metadata, never the source rows.

Detectors locate suspect cells and repairers propose values. Verification decides
which proposals the stated premises support, and transaction records let operators
inspect and reverse writes. This separation lets engineers measure where a correct
repair is lost and where an incorrect one gets through.
[Product decisions](PRODUCT.md#product-decisions)

The CLI ships separately from the playground, training, and model demos so a
local repair requires no web or model dependencies.

```mermaid
flowchart LR
    A["CSV/table store + optional schema"] --> B["Detectors"]
    B --> C["Repairers"]
    C --> D["SafetyFilter"]
    D --> E["Differential verify (SMTVerifier + DirectVerifier, fail-closed)"]
    E --> F["Transaction journal + source snapshot"]
    F --> G["CSV mutation"]
    G --> H["Byte-for-byte revert"]
```

## Runtime Layers

- **CLI and terminal UI**: Typer commands in `dataforge/cli/` with Rich output
  and a Textual constraint-review TUI. The registry in
  `dataforge/cli/__init__.py` is the implementation list. Qualification
  status, callers, protected state, readers, and recovery are
  [docs/operator/support.json](docs/operator/support.json); the generated
  [CLI reference](docs/docs/reference.md) restates that matrix. Qualified
  CSV repair and recovery commands are `repair`, `verify-apply`, `audit`,
  and `revert`. Qualified exact-batch commands are `approve-batch`,
  `apply-batch`, `undo-batch`, and `batch-status`. Demo journeys `watch`,
  `quickstart`, and `bench` are qualified separately. Inspection,
  experimental, and deferred commands remain in the generated reference;
  `release` is deferred and is not a public write surface.
- **Schema inference**: `dataforge.schema_inference` emits reviewable
  `SchemaInferenceResult` artifacts for profile and benchmark use. Inferred
  constraints must be written as `constraint_review_v1` artifacts and marked
  accepted before repair or verifier use. Pending and rejected candidates never
  affect repair behavior.
- **Detectors**: table scanners over `dataforge.table.TableLike` (CLI CSV
  reads use string-preserving `Table`; pandas `DataFrame` remains accepted)
  organized as an additive ensemble. Twelve issue families ship; see
  [docs/docs/detectors.md](docs/docs/detectors.md). Tier 0
  (`type_mismatch`, `decimal_shift`, `fd_violation`) own their cells in the queue. Tier 1
  (`missing_value`, `format_violation`, `categorical_normalization`, `outlier`,
  `duplicate_row`) are strictly additive - they only claim cells no tier-0 detector
  flagged, so a new detector can never enlarge what the queue already covered.
  `run_all_detectors` returns one issue per cell, ranked by (tier, severity, confidence,
  registration order). Detectors emit typed issues and never mutate data.
  **Tier is cell-ownership precedence, not write authority, and the two do not align.**
  Write authority is `CONSTRAINT_CHECKABLE_DETECTORS`, currently `fd_violation` and
  `missing_value` only - one tier-0 member and one tier-1 member. Two tier-0 detectors
  (`type_mismatch`, `decimal_shift`) were each removed from it on measurement. Reading tier
  as trustworthiness is the mistake that let `decimal_shift` bypass calibration; see
  `docs/trust/deterministic-is-not-sound.md`.
- **Detection vs correction**: detection (flagging an error) and correction
  (producing the exact value) are tracked separately. A class can be
  well-detected yet not auto-correctable when no correct value is derivable; such
  classes are detection-only and surfaced for review rather than guessed.
- **Calibration**: `dataforge.calibration` maps a proposal's confidence to an
  auto-apply/review decision via thresholds fit to a target precision, so breadth
  never lowers auto-apply precision below the bar. `dataforge.calibration_map`
  adds a post-hoc, monotone probability map (isotonic via pool-adjacent-violators,
  or Platt) fit per issue type on a calibration split, so a reported confidence
  reads as an honest probability (measured ECE 0.8533 -> 0.0 on real corrector
  samples). Because it is monotone it fixes calibration without changing the
  conformal-certifiable ranking. `dataforge.conformal` certifies each class's
  auto-apply threshold distribution-free and a Population Stability Index monitor
  downgrades auto-apply to review under drift; the calibrated score, the drift
  guard, and the certified threshold are combined in the engine's auto-apply gate.
- **Repairers**: deterministic proposal generators for shipped detector
  families. Optional LLM fallback remains explicit and is not part of the
  default write path.
- **LLM corrector** (opt-in, `allow_llm`): a grounded, contract-bound repairer
  (`repairers/llm_corrector.py`) for correction-bottleneck classes with no
  derivable value (missing-value fills, normalization, typos). Each sampled
  value must satisfy a `CorrectionContract` (detector finding + inferred
  type/domain/regex/FD, `repairers/contract.py`) and the same inferred-constraint
  guard the verifier enforces (`verifier/inferred.py`), so it can only propose
  values the verifier would accept. Confidence is a self-consistency agreement
  fraction. It is registered only when `allow_llm` is set (as a fallback behind
  the deterministic missing_value repairer, and as the correction path for
  format/categorical/outlier); with `allow_llm` off the registry and the write
  path are byte-identical. Corrector output is propose-not-apply: it surfaces as
  `suggested_fixes` and auto-applies only under a confirmed LLM write plus a
  calibrated per-class threshold (`calibration.py`).
- **Provable-only auto-apply**: every accepted fix is classified `proven`
  (deterministic OR verified against an authoritative schema) or
  `plausibility_only` (an LLM value with no authoritative schema, vetted only by
  the advisory inferred guard). Only proven fixes auto-apply; a plausibility-only
  fix is held (`review_reason="floor_cannot_verify"`) unless the explicit
  `allow_unproven_autoapply` opt-in is set, in which case the receipt records it
  truthfully as `plausibility_only`. This keeps the known inferred-guard gaps
  latent by construction, under any policy.
- **Trust certificate**: the receipt is a self-contained record (source/post
  hashes, `applied_fixes` with `verification_strength`, proof obligations, revert
  command). `certificate.verify_certificate` re-checks hashes and structural trust
  invariants; `certificate.reverify_certificate` re-derives ACCEPT per applied
  cell against the certified data and confirms the recorded strength labels are
  truthful. On the authoritative-schema path this re-derivation is run through the
  differential pair (SMT + Direct, fail-closed), so it is independent in data,
  execution, AND implementation (`reverify_independent_agreement`).
- **Safety**: constitution-backed policy checks that deny unsafe edits,
  row deletion, conflicting batch writes, and unconfirmed sensitive changes.
  Unconfirmed-LLM-write escalation covers both live and cached LLM provenance.
- **Verification (N-version)**: two independently-written constraint checkers
  enforce the authoritative-schema specification. The primary `SMTVerifier`
  (`verifier/smt.py`) compiles constraints into a z3 SMT problem; the diverse
  `DirectVerifier` (`verifier/direct.py`) evaluates the same spec by direct Python
  table inspection and imports no z3 (the shared result contract lives in the
  dependency-free `verifier/result.py`). `verifier/differential.py` runs both and
  combines them FAIL-CLOSED -- a fix auto-applies only when both accept, so a bug
  in either checker can only withhold a fix, never wave through a corrupting one.
  Default-on for the authoritative path via
  `RepairPipelineRequest.require_independent_agreement`; the schema-less advisory
  inferred guard remains single-implementation by design (it only gates
  non-auto-applying plausibility fixes). Equivalence is pinned by a Hypothesis
  suite that asserts the two agree over random schemas/tables/fixes.
- **Patch planning**: `PatchPlan` is the backend-neutral write contract for
  table stores. It records row identity, expected old values, forward SQL,
  rollback SQL, preflight probes, verifier obligations, safety verdicts, and
  audit metadata before any warehouse mutation.
- **Transactions**: append-only hash-chained JSONL journals, immutable source
  snapshots, post-state hash guards, local audit verification, and
  byte-for-byte CSV revert or backend rollback for proven table stores.
- **Benchmarks**: loaders for every dataset in `dataforge.datasets.registry`
  (`hospital`, `flights`, `rayyan`, `tax`), method runners, quota accounting, and
  generated markdown reports. `beers` was de-registered on 2026-07-12 and
  `get_dataset_metadata("beers")` now raises `KeyError`; this list is named from the
  registry rather than restated so it cannot drift out of step with it again.
- **OpenEnv environment**: HTTP and in-process environment with typed actions:
  `INSPECT_ROWS`, `SQL_QUERY`, `STAT_TEST`, `PATTERN_MATCH`, `HYPOTHESIS`,
  `DIAGNOSE`, `FIX`, and `ROOT_CAUSE`.
- **Verified agent**: an opt-in autonomous repair controller
  (`dataforge/agent/`) exposed as `dataforge repair --agent` and the MCP tool
  `dataforge_agent_repair`. It seeds with the deterministic floor, runs an
  autonomous policy over the residual issues, and routes every proposed `FIX`
  through the same safety constitution and SMT verifier before committing
  through the shared reversible transaction path. The policy backend is
  user-selectable: `hosted` (provider client, default; `--provider groq|gemini`;
  fails fast without an API key), `local` (trained model, offline), `deterministic`
  (floor only), or `custom:<name>` (registered via `register_policy`). Agent
  fixes are strictly additive on top of the verified floor, so the agent can
  never ship below the deterministic baseline. An agent value is LLM-derived, so it
  auto-applies only when *proven* (verified against an authoritative schema); otherwise
  it is held in `held_fixes` unless `--allow-unproven-autoapply` is set, and then it is
  recorded truthfully as not-proven. That gate is enforced inside `apply_transaction`
  itself, so it holds for any policy rather than depending on the controller invoking it
  — see `docs/trust/write-surface-uniformity.md` for why that distinction is load-bearing.
  A benchmark gate (`dataforge.bench.agent_promotion_verdict`,
  `dataforge.release.agent_gate`) blocks promotion to the default path until the
  agent beats baseline F1 with zero safety regressions.
- **Causal analyzer**: column-level DAG utilities, functional-dependency priors,
  PC discovery fallback, and minimal root-set analysis.
- **Playground**: The existing Azure Container App serves the FastAPI backend,
  React frontend, and documentation from one origin.
  [Azure deployment runbook](playground/web/DEPLOY.md)
- **Training and model demos**: SFT trajectory builders, GRPO reward/config
  hooks, readiness and release verifiers, Kaggle notebooks, Hub metadata, and a
  separate Gradio model-demo Space.
- **MCP integration**: nested standalone `dataforge-mcp/` source directory
  building the `dataforge_07_mcp` distribution and exposing structured DataForge
  tools over stdio by default.

## Safety Invariant

Every applied repair must follow this order:

```mermaid
sequenceDiagram
    participant Agent
    participant Repairer
    participant Safety
    participant Verify
    participant Journal
    participant Disk

    Agent->>Repairer: request proposed fix
    Repairer->>Safety: ProposedFix
    Safety->>Verify: accepted safety candidate
    Verify->>Journal: accepted verification result
    Journal->>Disk: write only after snapshot and journal
    Disk-->>Agent: applied transaction id
```

Dry-run paths may stop before mutation, but they should exercise the same
proposal, safety, and verification logic where feasible. Qualified CSV
`repair` and `verify-apply` follow this order. Exact approved batches bind
target, reviewed edits, current state, operator digest, and `undo-batch`
recovery; they are a distinct writer, not a detector pipeline. Invoice,
dispatch evidence, and report writes are experimental tracks with their own
contracts in [docs/operator/support.json](docs/operator/support.json). The
CLI, MCP server, playground API, verified agent, and OpenEnv environment
must preserve the invariant on the surfaces they actually operate.

## Data And Control Flow

```mermaid
flowchart TB
    subgraph Core["Core package"]
        CLI["CLI"]
        ENV["OpenEnv environment"]
        MCP["MCP tools"]
        API["Playground API"]
    end

    Core --> DET["Detectors"]
    DET --> REP["Repairers"]
    REP --> SAFE["Safety"]
    SAFE --> VER["Verifier"]
    VER --> TXN["Transactions"]

    BENCH["Benchmarks"] --> DET
    TRAIN["Training/eval scripts"] --> BENCH
    DOCS["Docs and release workflows"] --> BENCH
```

The core pipeline owns repair behavior. Surrounding surfaces can expose or test
the pipeline, but they should not create parallel write semantics.

## Table Stores

`dataforge.stores` contains the v1 table-store boundary:

- `CSVStore` wraps the existing release-gated CSV transaction engine.
- Qualified DuckDB writes use the approved-batch path (`dataforge-dbt`
  `apply-batch` / `undo-batch`), not detector-driven DuckDB repair.
- `DuckDBStore` remains a local warehouse conformance adapter. Detector-driven
  DuckDB apply, warehouse URIs, and general MCP repair tools are deferred in
  [docs/operator/support.json](docs/operator/support.json).
- Snowflake, BigQuery, and Databricks adapters emit non-mutating patch plans and
  refuse apply until credentialed conformance tests prove reversible semantics.

Warehouse apply is denied unless the patch plan has stable row identity,
preflight probes, rollback SQL, and deterministic verification evidence.

## Dependency Guidance

Core runtime dependencies in `pyproject.toml`:

- `pandas` and `numpy` for tabular data handling.
- `pydantic` for typed issues, fixes, schemas, environment observations, and
  release evidence.
- `typer`, `click`, `rich`, and `textual` for CLI and constraint-review UX.
- `pyyaml` for schema and constitution loading.
- `z3-solver` for SMT verification.
- `httpx` and `python-dotenv` for optional provider clients.

`pyarrow`, `tenacity`, `networkx`, `causal-learn`, `hyppo`, `scipy`,
`sqlglot`, `duckdb`, `cryptography`, `psycopg`, and `openpyxl` belong to
optional extras (`bench`, `causal`, `standing`, `reports`, `openenv`), not
the base install.

### A dependency deliberately NOT taken: `afd-measures`

`dataforge/premise_quality.py` implements `mu+` and `g3'` natively rather than depending on
`afd-measures` (MIT), which is the reference implementation from Parciak et al., ICDE 2024
and ships both. Recorded here because this repo's rules require justifying a dependency
before adding one, and the same reasoning applies to declining one.

Three reasons, in increasing weight:

1. `mu` is closed-form over the determinant groups `_fd_candidates` already builds. The
   dependency would wrap roughly fifteen lines of arithmetic.
2. Its signature takes a single-column `lhs` over a `pandas.DataFrame`, while the product's
   write path operates on `dataforge.table.Table`. Adopting it would push a DataFrame
   conversion into the product path and **reintroduce the measured-path/shipped-path gap**
   that `docs/trust/fd-repair-scalability.md` documents -- the one where harnesses measure
   different code than ships, so `DeterminantGroupIndex` caching behaves differently.
3. Its `mu` divides by `(r_size - domX_size)` unguarded, so an all-singletons determinant
   raises `ZeroDivisionError`. That is exactly the case a premise gate exists to reject, so
   it is a normal input here, not an edge case. A local implementation returns the limit.

The closed form is written out in `specs/SPEC_premise_quality.md` section 4 so the two can
be compared without installing anything, and the unit tests use hand-derived values rather
than the reference output.

Optional extras and scoped dependencies:

- `dev`: pytest, ruff, mypy, Hypothesis, benchmark, and Hub tooling.
- `bench`: provider clients plus `pyarrow` for benchmark/data-loading paths.
- `causal`: `networkx`, `causal-learn`, `hyppo`, and `scipy`.
- `standing` and `reports`: signed reporting and PostgreSQL/OOXML extras.
- `train`: pinned Kaggle SFT/GRPO stack.
- `eval`: plotting libraries for evaluation summaries.
- `playground`: FastAPI, Uvicorn, multipart upload, and rate limiting.
- `providers`: `tenacity` with the existing HTTP client extras.
- `openenv`: OpenEnv protocol dependency plus `duckdb` and `sqlglot`.
- `dataforge-mcp/`: source directory for the separate
  `dataforge_07_mcp` PyPI distribution with MCP dependencies.
- `playground-model/`: Gradio and model-demo dependencies only.

Frontend runtime dependencies in `playground/web/package.json` (five, deliberately
few): `react`, `react-dom`, `motion`, `papaparse`, `lucide-react`. The quantitative
visualisation layer adds **none**.

- The density overview renders with a plain 2D canvas. A WebGL library (`ogl`) was
  added on 2026-08-11 and removed on 2026-08-12 once the requirement that justified
  it was re-derived: row binning bounds the mark count at
  `bandCount x columns <= 140 x 128 = 17,920`, drawn once and never animated.
  Measured worst case in `e2e/density-throughput.spec.ts`: **5.60 ms median,
  6.70 ms worst**, inside a single 16 ms frame. A GPU path bought nothing, and
  because WebGL cannot be read back without `preserveDrawingBuffer`, it was also the
  only option that could not be pixel-verified.
- The detail view renders claims as DOM elements, not canvas marks. This follows the
  addressability law: a mark with individual identity is an object, so it is a
  focusable, labelled button, and its earned depth is a CSS `box-shadow` rather than
  a shader. Accessibility is satisfied by the markup instead of by a parallel table.

## Release Boundaries

- `dataforge_07` is the published PyPI/TestPyPI core CLI/library distribution
  (`0.1.6` recorded in `docs/evidence/pypi/publish_report.json`); release tags
  should be created only after local gates and PyPI trusted-publisher checks pass. It intentionally keeps the
  `dataforge` Python import namespace and CLI for the 0.1 line. The legacy
  `data_quality_env` package was DELETED on 2026-08-27, having been frozen
  compatibility material for the original OpenEnv RL hackathon environment that
  `dataforge.env` superseded. Release gates still verify that clean installs cannot
  import `data_quality_env`, so the name cannot return through the wheel, and
  `tests/regression/test_env.py` asserts it is not importable from the source tree
  either.
- `dataforge_07_mcp` is the nested standalone distribution published via
  `dataforge-mcp-v*` release tags (`0.1.4` recorded in
  `docs/evidence/pypi/publish_report.json`, run `52986198168`; prior `0.1.3` continuity archived in `docs/evidence/pypi/dataforge_07_mcp-0.1.3-backfill.json`).
- The release URL for the Playground is the Azure Container App's
  [Playground route](https://dataforge-playground.kindsand-04870c41.eastus2.azurecontainerapps.io/playground/).
- SFT datasets and checkpoints are Hugging Face artifacts verified by
  `scripts/model/verify_sft_release.py`.
- GRPO checkpoints are Hugging Face artifacts verified by
  `scripts/model/verify_grpo_release.py` before they can be cited as quality
  improvements.
- Generated Hugging Face staging directories are deployment artifacts, not
  canonical documentation sources.
