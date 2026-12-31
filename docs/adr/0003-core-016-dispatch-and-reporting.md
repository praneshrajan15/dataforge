# ADR 0003: Core 0.1.6 Dispatch Evidence, Inquiry, and Reporting Integration

- **Status**: Accepted (dispatch and reporting surfaces explicitly remain **experimental**)
- **Date**: 2026-12-25 (integrated 2026-12-18 through 2026-12-25)
- **Source commits**:
  - `97dead1` (2026-12-18) — integrate guarded data repair and experimental corrective reporting (`[skip ci]`, squash of `codex/session-8-business-understanding`)
  - `0bddfd3` (2026-12-19) — secure dependency profiles and qualify offline repair and reporting on `main`
  - `6b0a351` (2026-12-20) — delegated dispatch repairs from signed evidence through recovery (`evidence`)
  - `751afae` (2026-12-20) — investigate partial signed evidence under a bounded inspection grant (`investigate`)
  - `68d578f` (2026-12-21) — learn request priorities from complete evidence chains
  - `7bc0435` (2026-12-21) — optional paired request advice (`--pairs --profile`) and installed delivery verification
  - `d9d654e` (2026-12-21) — revocable dispatch learning (`--routes`) and qualify core `0.1.6`
  - `12f8d27` (2026-12-25) — close dispatch scoring gaps and repair release dependencies for core `0.1.6`
  - `89d7a8f` (2026-12-25) — record hosted core `0.1.6` publisher and installed downloads
- **Source files**: `dataforge/cli/{evidence,investigate,report}.py`, `dataforge/evidence/*`, `dataforge/reports/*`, `docs/operator/support.json`, `docs/operator/README.md`, `docs/evidence/pypi/publish_report.json`, `specs/SPEC_dispatch_evidence.md`, `CHANGELOG.md`

## Decision

1. Integrate guarded local repair, approved-batch execution/undo, interrupted-write
   recovery, and the standalone experimental reporting engine into `main`, then
   qualify offline installed editions and lock/advisory checks (`97dead1` → `0bddfd3`).
2. Add experimental dispatch-evidence workflows (`evidence` v1, `investigate` v2)
   with signed evidence, bounded inspection allowances, optional complete-chain
   learning, optional paired final-request advice (`--pairs --profile`), and
   optional revocable route planning (`--routes`), keeping existing defaults,
   grants, and guarded undo intact.
3. Ship **core `dataforge_07` `0.1.6`** on PyPI and TestPyPI (`89d7a8f`,
   `docs/evidence/pypi/publish_report.json`) while keeping `evidence`, `investigate`,
   `reconcile-csv`, `verify-invoice-report`, and `report` explicitly classified as
   **experimental** in `docs/operator/support.json`.
4. Keep checkpoint loading blocked across local agent, eval, and model-demo paths.

## Context / Alternatives

- `97dead1` merged a 453-file squash with `[skip ci]` (explicitly avoiding
  automatic image publication and noting verification on a prior tree); `0bddfd3`
  followed on `2026-12-19` to secure dependency profiles, enforce lock/advisory/
  mutation checks, split manual image publication from automatic verification, and
  qualify offline repair and reporting on `main`.
- `6b0a351` through `d9d654e` incrementally layered signed-evidence verification,
  bounded inquiry, chain learning, paired advice, and revocable `--routes` while
  keeping defaults unchanged and adding mutants and qualification checks.
- `12f8d27` closed false-win dispatch scorer gaps and repaired audited dependencies
  so `0.1.6` could be qualified without claiming a product win.
- Alternative approaches rejected or deferred prior to these commits (beyond the
  "keep defaults unchanged" and "no comparative superiority claim" notes in
  `CHANGELOG.md` and commit messages) are *owner confirmation pending*.

## Consequences

- `CHANGELOG.md` records `0.1.6` and `0.1.5` without claiming comparative
  superiority for `--routes`; synthetic action counts do not establish labor
  minutes.
- `dataforge_07` is verified on PyPI at `0.1.6`; `dataforge_07_mcp` source moved
  to `0.1.4` (`dataforge_07>=0.1.5,<0.2`) while its last recorded PyPI receipt is
  still `0.1.2` (tracked in `specs/QUESTIONS.md`, `Q-02`).
- `THREAT_MODEL.md` lists the new surfaces and flags unverified security areas
  (key lifecycle, replay windows, LibreOffice/UNO sandboxing, PostgreSQL/Blob
  hardening) as *owner/security review pending*.
- `DECISIONS.md` had zero entries for this entire wave; this ADR restores the
  decision record.

## Revisit Trigger

Revisit when promoting any experimental surface (`evidence`, `investigate`,
`invoice`, or `v2` reporting) to `qualified` in `docs/operator/support.json`,
publishing `dataforge_07_mcp` `0.1.4`, unblocking checkpoint loading, or changing
the default dispatch selector away from opt-in flags.
