# Architecture

DataForge's architecture serves the goal of advancing the frontier of autonomous
tabular data repair. For a local CSV repair, detectors find suspect cells,
repairers propose values, and verification checks whether the supplied premises
support a write. The transaction journal lets an operator inspect and reverse
an applied change. The CLI runs independently of the playground and model demos.
[Product mission](mission.md)

```mermaid
flowchart LR
    A["CSV + optional schema"] --> B["Detectors"]
    B --> C["Repairers"]
    C --> D["SafetyFilter"]
    D --> E["SMTVerifier"]
    E --> F["Transaction journal + source snapshot"]
    F --> G["CSV mutation"]
    G --> H["Byte-for-byte revert"]
```

## Runtime Layers

- **CLI and terminal UI**: Typer commands in `dataforge/cli/` with Rich output
  and a Textual constraint-review TUI. The registry in `dataforge/cli/__init__.py`
  exposes 23 top-level CLI commands (16 direct commands and 7 subcommand groups);
  see the [CLI reference](reference.md) and the
  [support index](https://github.com/praneshrajan15/dataforge/blob/main/docs/operator/support.json)
  for qualification status and caller contracts.
- **Detectors**: table scanners covering twelve issue families (only
  `fd_violation` and `missing_value` may auto-apply, and only from a declared
  functional dependency). Detectors emit typed issues and never mutate data.
  See [detectors](detectors.md).
- **Repairers**: deterministic proposal generators for shipped detector
  families. Optional LLM fallback remains explicit and is not part of the
  default write path.
- **Safety**: constitution-backed policy checks that deny unsafe edits,
  row deletion, conflicting batch writes, and unconfirmed sensitive changes.
- **Verification**: differential SMT (`SMTVerifier`) plus Direct
  (`DirectVerifier`) checks, fail-closed. A fix auto-applies only when both
  accept. UNKNOWN does not become ACCEPT.
- **Transactions**: append-only hash-chained JSONL journals, immutable source
  snapshots, post-state hash guards, local audit verification, and
  byte-for-byte revert.
- **Benchmarks**: Hospital and Flights active loaders (`beers` was excluded on
  2026-07-12; see `DECISIONS.md`), method runners, quota accounting, and
  generated markdown reports.
- **OpenEnv environment**: HTTP and in-process environment with typed actions:
  `INSPECT_ROWS`, `SQL_QUERY`, `STAT_TEST`, `PATTERN_MATCH`, `HYPOTHESIS`,
  `DIAGNOSE`, `FIX`, and `ROOT_CAUSE`.
- **Causal analyzer**: column-level DAG utilities, functional-dependency priors,
  PC discovery fallback, and minimal root-set analysis.
- **Playground**: Azure Container Apps serves the React/Vite browser UI,
  FastAPI API, and MkDocs site from one origin in the existing Azure
  subscription. [Deployment](deployment.md)
- **Training and model demos**: SFT trajectory builders, GRPO reward/config
  hooks, readiness and release verifiers, Kaggle notebooks, Hub metadata, and a
  historical Gradio model-demo Space (`playground-model/`, archived research
  surface; hosted deployment uses Azure Container Apps).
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
    participant SMT
    participant Journal
    participant Disk

    Agent->>Repairer: request proposed fix
    Repairer->>Safety: ProposedFix
    Safety->>SMT: accepted safety candidate
    SMT->>Journal: accepted verification result
    Journal->>Disk: write only after snapshot and journal
    Disk-->>Agent: applied transaction id
```

Dry-run paths may stop before mutation, but they should exercise the same
proposal, safety, and verification logic where feasible. The CLI, MCP server,
playground API, and OpenEnv environment must preserve this invariant.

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

## Product And Model Boundary

Models can contribute to autonomous repair by proposing values in the format
the repair pipeline accepts. The deterministic path then handles verification,
receipt generation, journaling, audit, and revert. A model's accuracy on a
benchmark and the correctness of the writes it leads to are measured separately.

Model evidence is reported on two separate tracks:

- **Raw research track**: unconstrained generation, strict parsing, repair F1,
  failure taxonomy, and slice scores. This is the only track used for model
  quality claims.
- **Product constrained track**: JSON Schema or grammar-constrained action
  shape, with parse reliability reported separately from repair correctness.
  It may improve product reliability, but it cannot hide weak repair F1.

`docs/evidence/ledger.json` is the canonical index for shipped, beta,
verified-research, failed-diagnostic, blocked, and roadmap evidence. Failed
training candidates can teach the next experiment, but they never unlock a
public model claim or downstream GRPO stage.

## Dependency Guidance

Core runtime dependencies in `pyproject.toml`:

- `pandas` for tabular data handling.
- `pydantic` for typed issues, fixes, schemas, environment observations, and
  release evidence.
- `typer`, `rich`, and `textual` for CLI and constraint-review UX.
- `pyyaml` for schema and constitution loading.
- `z3-solver` for SMT verification.

Optional extras and scoped dependencies:

- `bench`: provider clients plus `pyarrow` for benchmark/data-loading paths.
- `causal`: `networkx`, `causal-learn`, `hyppo`, and `scipy`.
- `dev`: pytest, ruff, mypy, Hypothesis, benchmark, and Hub tooling.
- `train`: pinned Kaggle SFT/GRPO stack.
- `eval`: plotting libraries for evaluation summaries.
- `playground`: FastAPI, Uvicorn, multipart upload, and rate limiting.
- `providers`: `httpx`, `tenacity`, and `python-dotenv` for optional LLM calls.
- `openenv`: OpenEnv protocol dependency plus `duckdb`, `sqlglot`, and
  statistical/causal dependencies.
- `dataforge-mcp/`: source directory for the separate `dataforge_07_mcp` PyPI
  distribution with MCP dependencies.
- `playground-model/`: Gradio and model-demo dependencies only.

## Release Boundaries

- `dataforge_07` is the PyPI/TestPyPI core CLI/library distribution. It
  intentionally keeps the `dataforge` Python import namespace and CLI for the
  0.1 line.
- `dataforge_07_mcp`, `dataforge_07_evals`, `dataforge_07_dbt`, and
  `dataforge_07_agent_patterns` are independently published side-package
  distributions backed by release evidence.
- SFT datasets and checkpoints are Hugging Face artifacts verified by
  `scripts/model/verify_sft_release.py`.
- GRPO checkpoints are Hugging Face artifacts verified by
  `scripts/model/verify_grpo_release.py` before they can be cited as quality
  improvements.
- GiGPO checkpoints are Hugging Face artifacts verified by
  `scripts/model/verify_gigpo_release.py` before the full model-family claim
  can pass.
- Generated Hugging Face staging directories are deployment artifacts, not
  canonical documentation sources.
