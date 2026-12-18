# DataForge engineering conventions

Use [AGENTS.md](AGENTS.md) for the applicable project rules, including the
main checkout's local instructions on the owner's laptop. The
[product constitution](PRODUCT.md#product-decisions) governs product choices.
Keep this file limited to durable conventions. Put investigations and dated
results in their own records.

## Changing behavior

- Identify the consumer, installed edition and real entry point. An import
  from a checkout cannot establish what a released wheel exposes. Reproduce
  the failure through the relevant surface and preserve a regression test.
- Keep core APIs under `dataforge/` and CLI registration in
  [the command registry](dataforge/cli/__init__.py). Keep MCP transport
  dependencies in `dataforge-mcp/`. Preserve package boundaries and avoid
  loose Python modules at the repository root.
- Follow the [contribution guide](CONTRIBUTING.md) for public contracts,
  dependencies, coding standards and checks. Update affected user instructions,
  agent descriptions and examples together. Exercise examples against the
  parser or server a caller actually uses.
- Preserve identifier spelling, null semantics, units and precision. Capture
  explicit parsing rules for ambiguous CSVs. Z3 mathematical reals and
  floating-point calculations can disagree. Check the representation the
  receiver consumes.
- For portable source-text comparisons, specify line-ending normalization.
  For file identity, signed artifacts and recovery, preserve the actual bytes.

## Repairs and evidence

- Separate who may act, what the rules allow, which value the evidence
  supports and what the receiver actually observed. Model output, table
  contents, a typed value and a passing validator supply no new authority.
- Preserve the [safety invariant](PRODUCT.md#8-the-safety-invariant-must-hold-on-every-surface).
  Verify the target, applicable rules and preconditions. Exercise a wrong
  proposal that satisfies a weak rule. Keep unrelated work intact.
- Record the premise and its origin. A declared rule comes from the operator.
  A mined rule comes from observed data. A rule selected using clean answers
  belongs to the oracle comparison. Keep held-out answers out of proposed
  repairs, rule selection, context and tuning.
- Separate detected, proposed, accepted, written, held, rejected and recovered
  outcomes. When writes are zero inspect the receipt, safety verdict and
  reason. Count damage to previously correct values. Validate effects through
  an independent reader and preserve failed observations.
- For corpus work, the `beers` exclusion remains in force. Preserve frozen
  historical artifacts. Select other datasets by error profile and measure
  each relevant baseline before ranking. Historical hospital results are
  neither release floors nor evidence about a new workflow. See
  [detector evidence](docs/trust/bypass-allowlist-evidence.md) and
  [the effect of confirmation](docs/trust/fd-repair-yield-mechanism.md).

## Engineering limits

Tie each threshold to a measurable failure and an enforcing test. Retain the
observed baseline and a counterexample that must fail. Replace a protection
only after showing that its successor catches at least the same failures.
Use deterministic work counts when wall-clock measurements vary by host.
Resource and time limits bound execution costs. Expiration, missing evidence
and an interrupted check must remain visible to the operator.

Keep research-only dependencies in isolated profiles. A successful resolver
cannot authorize checkpoint loading. Review the [security policy](SECURITY.md)
before changing any installation or build path.
