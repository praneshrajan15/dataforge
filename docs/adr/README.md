# Architecture Decision Records (ADRs)

ADRs record DataForge architectural and governance decisions made after the
`2026-10-29` freeze of [DECISIONS.md](../../DECISIONS.md). Earlier decisions
remain preserved verbatim in `DECISIONS.md`.

## Format

Each ADR records:

- **Status** (`Proposed` | `Accepted` | `Superseded` | `Deprecated`)
- **Date**
- **Source commits / files**
- **Decision**
- **Context / Alternatives** (only facts verified in git history or repo files;
  unrecorded rationale is marked *owner confirmation pending*)
- **Consequences**
- **Revisit trigger**

## Index

| ADR | Date | Status | Title |
| --- | --- | --- | --- |
| [0001](0001-azure-container-apps-only.md) | 2026-12-10 | Accepted | Single-origin Azure Container Apps as sole live deployment target |
| [0002](0002-autonomous-tabular-repair-mission.md) | 2026-12-10 | Accepted | Autonomous tabular data repair as the sole product mission |
| [0003](0003-core-016-dispatch-and-reporting.md) | 2026-12-25 | Accepted (experimental surfaces retained) | Core 0.1.6 dispatch evidence, inquiry, and reporting integration |
| [0004](0004-documentation-truth-architecture.md) | 2026-12-31 | Accepted (Wave 1 in progress) | Documentation truth architecture and Diátaxis separation |
| [0005](0005-lifecycle-and-deprecation-policy.md) | 2026-12-31 | Proposed (session default) | Lifecycle, deprecation, retention, and identity policy (Q-03–Q-10) |
