# Guarded repair rules v1

Status: experimental (flagship expansion track; aligned with `PRODUCT.md` §12 and `docs/operator/support.json`)
Owner: unassigned (pending owner assignment)

`guarded_repair_rule_v1` captures recurring, adjudicated data-cleaning logic as
strictly typed, side-effect-free, revocable rules verified before execution —
without arbitrary `eval`, dynamic Python execution, or model weight training.

## Allowed templates

Only four closed, typed templates are valid:

| Template | Required parameters | Basis / invariant guard |
| --- | --- | --- |
| `minor_to_major_scale` | `divisor` (must be `"100"`), `source_basis`, `target_basis` | Exact `Decimal` division by 100; integer minor-unit input only |
| `gross_net_reconcile` | `tax_rate` (exact decimal in `[0, 1)`), `direction` (`"net_to_gross"` or `"gross_to_net"`), `source_basis`, `target_basis` | Exact `Decimal` rounding (`ROUND_HALF_EVEN`) to 2 decimal places; preserves sign/nonnegativity |
| `fx_convert_dated` | `from_currency`, `to_currency`, `rate` (positive exact decimal), `effective_cutoff` | Currency must match `from_currency`; delivered amount and currency become the converted amount and `to_currency` |
| `vendor_alias_map` | `column`, `mapping` (bounded dict of `alias -> canonical`, max 256 entries), `evidence_id` | Bijective or deterministic many-to-one mapping backed by signed notice/evidence ID |

`cutoff_revision_select` is withdrawn. Selecting an authorized revision would
mutate the identity column `revision`, which this contract forbids, and the
previous loader accepted the template without performing a select. A rule that
names `cutoff_revision_select` is unloadable until a later revision of this
spec can select without widening write authority.

## Lifecycle and fail-closed verification

Every rule transitions strictly through `candidate -> active -> suspended | revoked`:

1. **Propose (`candidate`):** Parameters may originate from a human steward,
   deterministic miner, or external tool-calling LLM. Unrecognized templates or
   extra JSON fields are rejected (`extra="forbid"`, `strict=True`).
2. **Differential verification:** Candidate transformations are translated to
   proposed fixes and checked through `dataforge.verifier.differential.differential_verify`
   (`SMTVerifier` + `DirectVerifier`, fail-closed) against the declared schema
   (nonnegativity, accepted values, types, protected primary keys). Any
   disagreement or rejection blocks activation.
3. **Disjoint held-out conformal certification:** A candidate rule must be
   evaluated on a held-out calibration slice of permissioned adjudicated
   outcomes disjoint from the data that proposed it. Using
   `dataforge.conformal.certify_threshold` (with explicit pre-specified grid
   `[0.5, 0.75, 0.9, 0.95, 1.0]` and `prune_infeasible=True`), rules that lack
   sufficient support or exceed error budget `alpha` stay uncertified
   (`ABSTAIN_THRESHOLD`) and cannot auto-execute.
4. **Steward activation (`active`):** Requires explicit `expires_edition` and
   `calibration_digest`. Active rules execute deterministically via `Decimal`
   arithmetic at zero LLM token cost, emitting `rule_id` and
   `calibration_digest` into `invoice_evidence_proof_v2`.
5. **Auto-suspend on contradiction or drift (`suspended`):** The first
   contradiction between an active rule's output and an authoritative issuer
   source, or a `population_stability_index` exceeding `psi_limit` (default
   `0.25`), immediately transitions the rule to `suspended`, records the event,
   and routes affected rows to `hold`. Reactivation requires a fresh
   calibration slice and steward approval.

## Revocation and non-interference

- Rules never modify identity columns (`invoice_id`, `currency`, `revision`)
  except `fx_convert_dated` updating `currency` strictly when authorized.
- Every rule application is scoped by `scope_predicate` (exact equality filters
  over non-target columns); empty scope predicates require explicit steward
  opt-in (`allow_global_scope: true`).
