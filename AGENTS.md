# Working on DataForge

Start with the requested outcome and applicable constraints. On the owner's
laptop, apply `DATAFORGE.local.md` from the main checkout (including linked
worktrees). On hosted runners or fresh clones where that file is absent, skip
it and follow this file plus the workflow's scoped inputs. (*Why:* laptop
hardware limits are host-specific; *revisit:* if those limits move into shared
policy.)

## Choose the relevant guidance

Use only the reference that governs your task — there is no general reading
sequence.

- **Product decisions.** DataForge's mission is autonomous tabular data repair.
  Apply the [product decision standard](PRODUCT.md#product-decisions) when
  changing what someone can delegate, what can be written, or what the product
  claims. Routine maintenance within an existing contract can use its
  established evidence.
- **Engineering.** Identify the actual caller and edition. Follow
  [engineering conventions](CLAUDE.md), the
  [contribution guide](CONTRIBUTING.md), and open items in
  [specs/QUESTIONS.md](specs/QUESTIONS.md). Historical plans do not authorize
  new work. (*Why:* plans reflect past context; *revisit:* only when adopted in
  a current spec or contract.)
- **Operating on data.** Use
  [dataforge-verify](.agents/skills/dataforge-verify/SKILL.md) for supported
  proposals, approvals, receipts, and undo. It supplies guidance, never
  authority. Code review and repo checks do not require this skill.
- **Machine index & retired paths.** Check [llms.txt](llms.txt) for curated
  documentation links and the explicit **Do Not Use** list of retired hosts,
  commands, and paths. (*Why:* agents reuse stale names from memory or old
  issues unless barred explicitly; *revisit:* when a retired surface changes
  status in `docs/operator/support.json`.)
- **Qualification & recovery.** Use the
  [support matrix](docs/operator/support.json) and
  [operator guide](docs/operator/README.md) to check who can authorize a write,
  protected state, independent reader, and recovery procedure.
- **Service deployment.** Only the existing Azure account and subscription are
  in scope for authorized hosting work; follow
  [playground/web/DEPLOY.md](playground/web/DEPLOY.md). Old hosting directions
  are historical. (*Why:* unretired old paths point at dead origins; *revisit:*
  only if the owner formally migrates hosting.) Data repair, test fixtures, and
  transaction undo do not require deployment.

## Establish what actually happened

Trace the change from input and authorization to the result the intended
consumer reads. For a repair, test a tempting wrong answer, a protected value,
a stale input, and the relevant recovery path. (*Why:* validator-green runs can
still corrupt protected cells or fail rollback; *revisit:* never while writes
are supported.)

If evidence is incomplete, name exactly what remains unresolved and continue
independent safe work. Report what ran, where, on which revision, and what it
establishes. A skipped, unavailable, or differently scoped check remains
outstanding. (*Why:* missing evidence masquerading as green hides regressions;
*revisit:* never.)

## Maintain qualification

Check the exact revision, including dependency inventories and the restore
job. Keep experiments and historical evidence distinct from supported effects.
Inspect workflow event filters and permissions before publishing: a passing
build gives no permission to publish an image, deploy a service, spend money,
or process operational data. Keep private records outside the publication set.
(*Why:* build success and release authority are separate boundaries; *revisit:*
never.)
