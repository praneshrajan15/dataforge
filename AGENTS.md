# Working on DataForge

On the owner's laptop, apply `DATAFORGE.local.md` from the main checkout,
including in linked worktrees. A hosted check needs only its scoped inputs.
Start with the requested outcome and applicable constraints. Use the references
below for decisions they govern. There is no general reading sequence.

## Choose the relevant guidance

- **Product decisions.** DataForge's mission is autonomous tabular data repair.
  Apply the [product decision standard](PRODUCT.md#product-decisions) when changing
  what someone can delegate, what can be written or what the product claims.
  Routine maintenance within an existing contract can use its established evidence.
- **Engineering.** Identify the actual caller and edition. Follow
  [engineering conventions](CLAUDE.md) and the [contribution guide](CONTRIBUTING.md)
  for changed behavior, tests, and public contracts. Historical plans do not
  authorize new work. Check local changes and workflow triggers before publishing.
- **Operating on data.** Use [dataforge-verify](.agents/skills/dataforge-verify/SKILL.md)
  for supported proposals, approvals, receipts and undo. It supplies guidance,
  never authority. Code review and repository checks do not require this skill.
- **Service deployment and recovery.** Only the existing Azure account and
  subscription are in scope for authorized hosting work. Follow the
  [Azure deployment runbook](playground/web/DEPLOY.md). Old hosting directions
  are historical. Data repair, test fixtures and transaction undo do not require
  deployment.

## Establish what actually happened

Trace the change from its input and authorization to the result the intended
consumer reads. For a repair, test a tempting wrong answer, a protected value,
a stale input and the relevant recovery path. If evidence is incomplete,
identify exactly what remains unresolved and continue independent safe work.
Report what ran, where, on which revision, and what the result can establish.
A skipped, unavailable or differently scoped check remains outstanding.
