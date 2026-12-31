# ADR 0005: Lifecycle, Deprecation, Retention, and Identity Policy

- **Status**: Proposed — adopted as session default on 2026-12-31; owner override welcome via PR
- **Date**: 2026-12-31
- **Source commits / files**: `dataforge/cli/repair.py`, `dataforge/safety/filter.py`, `dataforge/transactions/revert.py`, `dataforge/bench/report.py`, `dataforge/release/full_vision.py`, `pyproject.toml`, `CHANGELOG.md`, `docs/operator/support.json`, `.github/workflows/anchor-truth.yml`, `specs/QUESTIONS.md`, [ADR 0004](0004-documentation-truth-architecture.md)

## Decision

These session defaults resolve the lifecycle, deprecation, retention, and identity
questions tracked in [specs/QUESTIONS.md](../../specs/QUESTIONS.md) (`Q-03`–`Q-10`).
Any item may be overridden by the repository owner via PR.

1. **`Q-03` — `repair` CLI exit contract (`0`/`1`/`2`).** Remove the dead,
   zero-caller `_exit_code_for_result` helper from `dataforge/cli/repair.py` and
   retain the shipped `0`/`1`/`2` exit contract (`0` = fixes produced, `1` = no
   fixes written or apply-path error, `2` = usage, argument, or dry-run failure).
   Exit code `3` is reserved solely for a future versioned contract change.
2. **`Q-04` — `dataforge15` / `dataforge15-*` console aliases.** Deprecate
   `dataforge15` and companion `dataforge15-*` staging console aliases for the
   `0.1.x` release line, targeting removal in `0.2.0`. Keep them registered
   throughout `0.1.x` so existing callers are not broken.
3. **`Q-05` — `0.2.0` changelog draft numbering.** Retire the never-tagged
   `2026-07-15` `0.2.0 (unreleased)` draft under **Unreleased (superseded
   numbering)** in [CHANGELOG.md](../../CHANGELOG.md), preserving all bullets
   verbatim. Reserve `0.2.0` for the next intentional breaking release with fresh
   release notes.
4. **`Q-06` — Corpus and artifact retention policy.** Keep `documentation/`
   separate from canonical `docs/` as an external reference corpus. Retain
   `archive/`, `experiments/`, and `benchmark_results/` frozen and historical.
   **Owner-only archival decision:** SHA-256-locked `documentation/01_sources/`
   contains **5 third-party email addresses** and **66 local ingest paths** inside
   checksummed verbatim web-archive files; deciding whether to redact and re-hash
   or retain them verbatim as a public web archive requires an explicit owner
   decision in [specs/QUESTIONS.md](../../specs/QUESTIONS.md).
5. **`Q-07` — `confirm_escalations` and `LEGACY_UNVERIFIED` v1 journals.**
   Deprecate the blanket `confirm_escalations` alias
   (`dataforge/safety/filter.py`) through the `0.1.x` line, targeting removal in
   `0.2.0`; callers should migrate to explicit granular confirmation flags.
   Retain `LEGACY_UNVERIFIED` v1 transaction journal support
   (`dataforge/transactions/revert.py`) **permanently** for read-only `audit`
   inspection (exit `1`) and byte-checked `revert` recovery — never silently break
   historical backup recovery.
6. **`Q-08` — `anchor_truth.py` CI workflow.** Wire
   `scripts/ci/anchor_truth.py` into the dedicated workflow
   `.github/workflows/anchor-truth.yml` with `workflow_dispatch`, weekly
   `schedule`, and path-filtered `push`/`pull_request` triggers under read-only
   permissions (`contents: read`).
   *Dual-anchor addendum (2026-12-31):* Hosted attribution (run `52993955816`,
   `docs/evidence/benchmarks/anchor-drift-2026-12-31.json`) confirmed that
   `ac7fd5c`'s identifier-role guard in `dataforge/detectors/decimal_shift.py`
   removed 13 clean-cell identifier false positives (`hospital.index` values
   `4`–`7` at 0-based rows `3`–`6`, and `flights.tuple_id` values `1`, `9`–`16`
   at 0-based rows `0`, `8`–`15`) with `tp` and `fn`
   unchanged (`hospital` `tp=451, fp 120 -> 116, fn=58`; `flights`
   `tp=0, fp 9 -> 0, fn=4920`). Frozen `eval/results/agent_comparison.json`
   remains byte-identical (`7a893cd6cc1fecbd353184036b0e637f56ab8db7`, pinned
   by `scripts/ci/synthetic_anchor.py`); `scripts/ci/anchor_truth.py` and
   `.github/workflows/anchor-truth.yml` track the clean hosted snapshot
   `eval/results/agent_comparison_2026-12-31.json` (`git_dirty: false`).
7. **`Q-09` — `BENCHMARK_REPORT.md` Provenance & Errata.** Render Provenance &
   Errata (snapshot commit/dirty metadata and the 2026-09-12 Cocoon flights
   correction) directly from `dataforge/bench/report.py` without mutating frozen
   `eval/results/*.json` artifacts.
8. **`Q-10` — Canonical GitHub handle and `0.1.0` OIDC history.** Use
   `praneshrajan15` as the canonical forward GitHub handle across documentation,
   package metadata, and releases. Retain
   `EXPECTED_PUBLISHER_REPOSITORY = "Aegis15/dataforge"` in
   `dataforge/release/full_vision.py` immutably so historical `0.1.0` PyPI OIDC
   attestations continue to verify.

## Context / Alternatives

- Before this ADR, `Q-03`–`Q-10` remained open in `specs/QUESTIONS.md` without
  written deprecation horizons, retention boundaries, or CI/generator ownership.
- **Alternative rejected (`Q-03`):** Silently activating exit code `3` on
  `0.1.x` breaks callers relying on the shipped `0`/`1`/`2` contract.
- **Alternative rejected (`Q-04`, `Q-07`):** Removing `dataforge15*` aliases or
  `confirm_escalations` mid-`0.1.x`, or dropping `LEGACY_UNVERIFIED` v1 revert
  support, breaks existing users or historical backup recovery.
- **Alternative rejected (`Q-09`):** Hand-editing `BENCHMARK_REPORT.md` or
  mutating frozen `eval/results/*.json` fails `scripts/ci/benchmark_truth.py` or
  corrupts historical evidence.
- **Alternative rejected (`Q-10`):** Rewriting historical `Aegis15/dataforge`
  OIDC publisher constants invalidates `0.1.0` provenance verification.

## Consequences

- `0.1.x` maintains backward compatibility for `dataforge15*` aliases,
  `confirm_escalations`, and `repair` exit codes `0`/`1`/`2`; `0.2.0` carries the
  first planned breaking removals.
- Historical evidence remains immutable (`CHANGELOG.md` superseded draft,
  `eval/results/*.json`, `LEGACY_UNVERIFIED` v1 journals, `0.1.0` OIDC constant).
- External/secret/release decisions remain explicitly open for the owner in
  [specs/QUESTIONS.md](../../specs/QUESTIONS.md): optional standalone security
  email/PGP (`Q-01`), actual PyPI publish of `dataforge_07_mcp` `0.1.4` (`Q-02`),
  `documentation/01_sources/` redaction/re-hash vs verbatim retention (`Q-06`),
  and remote `git push` / PR creation to run hosted GitHub Actions (`Q-11`).

## Revisit Trigger

Revisit when preparing the `0.2.0` breaking release, when the owner overrides
any session default via PR, when `documentation/01_sources/` archival redaction
is decided, or when `anchor-truth.yml` requires schedule or path updates.
