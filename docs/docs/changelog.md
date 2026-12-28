# Changelog

For releases after `0.1.0` (`0.1.2`–`0.1.6`) and current Azure hosting details, see the canonical root [CHANGELOG.md](https://github.com/praneshrajan15/dataforge/blob/main/CHANGELOG.md).

## 0.1.0rc1

- Added `dataforge constraints review` with a Textual review UI for
  `constraint_review_v1` artifacts.
- Added deterministic review flags for CI: `--accept`, `--reject`,
  `--pending`, `--note`, `--dry-run`, `--output`, `--json`, and `--no-tui`.
- Added artifact integrity checks for duplicate candidate IDs, tampered
  candidate payloads, strict source metadata, and atomic safe rewrites.
- Added an RC-first TestPyPI workflow using trusted publishing and an installed
  package smoke for profile, constraint review, repair, and release doctor.
- Guarded the real PyPI workflow so pre-release versions cannot publish there.
- Added explicit `receipt_version` on public repair receipts while preserving
  the existing `schema_version` field for compatibility.

## 0.1.0

- Renamed final public package targets from staging `dataforge15*` names to
  the PyPI-safe `dataforge_07*` distribution family while keeping the
  `dataforge` CLI/import namespace.
- Added the `dataforge release full-vision` external gate for PyPI/TestPyPI,
  Cloudflare Workers playground, dbt-duckdb, design-partner, and model-family evidence.
- Added the CLI-first DataForge repair pipeline with profile, repair, revert,
  and bench commands.
- Added detectors for type mismatches, decimal shifts, and functional
  dependency violations.
- Added deterministic repairers, safety checks, SMT verification, and
  reversible transaction journals.
- Added OpenEnv-compatible environment actions and causal root-cause analysis.
- Added benchmark generation from committed evidence.
- Added Hugging Face Space and Cloudflare frontend playground sources.
- Added model-training and release-verification scaffolding for SFT and GRPO
  research workflows.
