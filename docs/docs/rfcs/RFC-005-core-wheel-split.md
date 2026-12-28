# RFC-005: Splitting Non-Core Subsystems Out of `dataforge_07`

- **Status:** Proposed (documentation only; no packaging changes in this revision)
- **Date:** 2026-12-27
- **Governing policy:** [PRODUCT.md](https://github.com/praneshrajan15/dataforge/blob/main/PRODUCT.md#product-decisions), [support.json](https://github.com/praneshrajan15/dataforge/blob/main/docs/operator/support.json)

## Problem

At `1621ce1`, `dataforge/` carries ~63.8k LOC. Roughly 39% (~24.8k LOC) consists of
non-core islands unrelated to deterministic/verified CSV repair:

- `dataforge/reports/` (~6.6k LOC; hosted-CI `/tmp` sockets, UNO/Calc, GHA bridges)
- `dataforge/bench/` and `dataforge/datasets/` (~8.6k LOC)
- `dataforge/release/` (~3.7k LOC)
- `dataforge/evidence/` (~2.9k LOC)
- `dataforge/env/` and `dataforge/causal/` (~2.1k LOC)
- `dataforge/invoice_*.py` (~882 LOC; USD-only vertical at package root)

Shipping these inside the core `dataforge_07` runtime wheel widens the dependency,
attack, and `pip-audit` surface for callers that only need `profile`, `repair`,
`verify-apply`, `audit`, `revert`, or exact approved batches.

## Proposed Boundary

1. **Core wheel (`dataforge_07`):** `engine/`, `detectors/`, `repairers/`, `safety/`,
   `verifier/`, `transactions/`, `attestation/`, `domain/`, `stores/`, `approved_batch.py`,
   `certificate.py`, `witness.py`, `sql_sandbox.py`, `cli/` (core commands).
2. **Separate distributions / namespace plugins:**
   - `dataforge_07_reports` (`dataforge.reports` + `dataforge.evidence`)
   - `dataforge_07_invoice` (`invoice_reconciliation`, `invoice_proof`, `invoice_report`)
   - `dataforge_07_bench` (`dataforge.bench`, `dataforge.datasets`)
   - `dataforge_07_env` (`dataforge.env`, `dataforge.causal`)
   - Move `dataforge.release` to repository tooling (`scripts/release/`) unless an external
     CLI consumer is named.

## Migration Gates (Required Before Moving Any Module)

1. Update `docs/operator/support.json` and `docs/operator/dependencies.md` for every
   caller whose import or CLI subcommand moves.
2. Add compatibility re-exports for one minor release (or explicit major-version break).
3. Update `test_map.json`, `scripts/ci/backend_gate.py`, `scripts/ci/gate_population.py`,
   and `scripts/ci/installed_release_gate.py` so every moved module keeps clean-install
   and recovery verification.
4. Keep `pyproject.toml` extras backward-compatible (`pip install dataforge_07[standing]`
   resolves the split packages).
5. Run hosted GitHub Actions lock generation (`uv lock --check`), pip-audit, SBOM, and
   TestPyPI rehearsal before tagging any split release.
