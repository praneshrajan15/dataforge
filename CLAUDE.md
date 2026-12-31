# DataForge engineering conventions

Use [AGENTS.md](AGENTS.md) for project routing and local-file fallback,
[llms.txt](llms.txt) for the curated docs index and retired-surface list,
[PRODUCT.md](PRODUCT.md#product-decisions) for product choices, and
[CONTRIBUTING.md](CONTRIBUTING.md) for contribution workflow, coding style,
dependency policy, and checks. Keep this file limited to durable conventions
and well under the `tests/unit/test_claude_md_scope.py` budget; put
investigations, dated results, and host/sandbox instructions elsewhere.

## Changing behavior

- Identify the consumer, installed edition, and real entry point; reproduce
  failures through that surface with a regression test. *Failure mode:* a
  checkout import can pass while a released wheel is missing files or entry
  points.
- Keep core APIs in `dataforge/`, CLI registration in
  [the command registry](dataforge/cli/__init__.py), and MCP transport deps
  in `dataforge-mcp/`. Avoid loose root-level `.py` modules and never reinstall
  the deleted `data_quality_env` package. *Failure mode:*
  leaked root modules and crossed package boundaries break wheel audits and
  `tests/regression/test_env.py`. *Revisit:* never while `dataforge/` is canonical.
- Keep user docs, agent descriptions, and examples synchronized, and exercise
  examples against the real parser or server. *Failure mode:* unexecuted
  examples drift silently into broken commands or wrong schemas.
- Preserve identifier spelling, null semantics, units, precision, and explicit
  CSV parsing rules. Compare Z3 mathematical reals against floating-point
  values in the representation the receiver consumes. *Failure mode:* silent
  rounding or float/real mismatch approves invalid cells or drops leading zeros.
- Specify line-ending normalization for portable source-text comparisons; keep
  raw bytes for file identity, signed artifacts, and recovery. *Failure mode:*
  CRLF/LF rewriting breaks digests, attestations, and byte-exact undo.

## Repairs and evidence

- Separate who may act, what the rules allow, which value evidence supports,
  and what the receiver actually observed. Model output, table contents, typed
  values, and passing validators confer no new authority. *Failure mode:*
  confusing validation with permission allows unauthorized writes.
- Preserve the [safety invariant](PRODUCT.md#8-the-safety-invariant-must-hold-on-every-surface).
  Verify target, applicable rules, and preconditions; test a tempting wrong
  proposal that satisfies a weak rule. *Failure mode:* weak rules admit
  plausible but corrupting edits without raising an error.
- Record each premise and its origin: operator-declared, data-mined, or
  clean-answer oracle comparison. Accepted data-mined constraints verify only;
  they never authorize writes without a declared schema or explicit opt-in.
  Keep held-out answers out of proposed
  repairs, rule selection, context, and tuning. *Failure mode:* label leakage
  produces fabricated repair yield that collapses on real inputs, and mined
  rules over-write on unseen tables. *Revisit:* only with cross-table evidence
  satisfying `PRODUCT.md#product-decisions`.
- Separate detected, proposed, accepted, written, held, rejected, and
  recovered outcomes. Inspect the receipt, safety verdict, and reason on zero
  writes; count damage to previously correct values; validate via an
  independent reader. *Failure mode:* conflating proposed or held edits with
  safe writes hides regressions and data loss.
- Keep the `beers` exclusion in force for corpus work and preserve frozen
  historical artifacts. Select other datasets by error profile and measure
  each baseline before ranking; historical hospital results are neither release
  floors nor evidence for a new workflow. *Failure mode:* cherry-picked or
  stale baselines misrepresent capability. See
  [detector evidence](docs/trust/bypass-allowlist-evidence.md) and
  [the effect of confirmation](docs/trust/fd-repair-yield-mechanism.md).

## Engineering limits

- Tie each threshold to a measurable failure, enforcing test, observed
  baseline, and failing counterexample; replace a guard only after proving
  its successor catches at least the same failures. *Failure mode:* arbitrary
  thresholds rot or turn vacuous while staying green.
- Use deterministic work counts when wall-clock timings vary by host; bound
  resource and time costs; keep expirations, missing evidence, and interrupted
  checks visible. *Failure mode:* flaky timings invite skipping checks, and
  hidden expirations silently disable guards.
- Keep research-only dependencies in isolated profiles; a clean resolver
  cannot authorize checkpoint loading. Review [SECURITY.md](SECURITY.md) before
  changing any install or build path. *Failure mode:* mixing research stacks
  widens the advisory and unsafe-deserialization surface.
