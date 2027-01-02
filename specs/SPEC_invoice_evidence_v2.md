# Evidence-backed invoice reconciliation v2

Status: experimental (flagship expansion track; aligned with `PRODUCT.md` §12 and `docs/operator/support.json`)
Owner: unassigned (pending owner assignment)

`invoice_evidence_v2` extends [invoice CSV reconciliation v1](SPEC_invoice_reconciliation.md)
from a single-source, all-or-nothing USD check into a multi-source, budgeted,
row-scoped reconciliation engine with cancelling-total detection, explicit
amount-basis enforcement, and journal-free receiver replay.

`invoice_csv_reconciliation_v1` remains unchanged and continues to apply by
default when a v1 authorization file is supplied.

## Authorization contract

Save the authorization inside a private operator directory (`state_root`).
Keep every source export, optional supplemental page directory, and the clock
file inside `state_root`, and keep the target CSV outside `state_root`.
Duplicate JSON keys are invalid.

```json
{
  "version": "invoice_evidence_v2",
  "authorization_id": "billing-close-2026-12-r1",
  "target": "/absolute/disposable/invoices.csv",
  "source": "/absolute/operator/issuer.csv",
  "source_sha256": "<64 lowercase hex characters>",
  "issuer": "billing-ledger",
  "edition": "2026-12-r1",
  "amount_basis": "gross_total_usd_major",
  "release_mode": "all_or_nothing",
  "staged_output": null,
  "held_output": null,
  "budget": 0,
  "supplemental_pages": [],
  "replies_dir": null,
  "currency": "USD"
}
```

### Release modes

- **`all_or_nothing` (default):** Safe for aggregate-locked financial closes.
  Any missing, ambiguous, stale, basis-mismatched, or contradictory row holds
  the entire target untouched (while still reporting row-level verdicts and
  exact missing page IDs).
- **`row_scoped` (opt-in):** Requires absolute resolved paths for
  `staged_output` and `held_output` outside `state_root` and distinct from
  `target` and `source`. Never mutates `target` in place: verified repairs
  and confirmed rows are written atomically to `staged_output`, and every
  unresolved row (with `reason_code`, `evidence_ids`, and `missing_pages`) is
  written to `held_output`. The original `target` stays intact until the
  downstream recipient consumes the pair.

### Supported amount bases

Every authorization explicitly binds one `amount_basis`:

- `gross_total_usd_major` — nonnegative decimal dollars with up to 2 fractional digits (US grouping allowed).
- `net_total_usd_major` — nonnegative net decimal dollars with up to 2 fractional digits.
- `gross_total_usd_minor` — nonnegative integer minor units (cents, no decimal point or grouping).

No silent coercion between bases (e.g. cents to dollars or net to gross) is
permitted. Only an authorized `guarded_repair_rule_v1` rule (see
[SPEC_guarded_repair_rules.md](SPEC_guarded_repair_rules.md)) with explicit
precondition and postcondition bases may transform an input amount basis.

## Cancelling-total invariant

Every `(invoice_id, currency, revision)` identity is verified individually.
Aggregate column equality never clears disagreeing rows. The receipt records:

- `target_total`: sum of parseable target amounts.
- `reference_total`: sum of matched issuer reference amounts.
- `net_delta`: `reference_total - target_total`.
- `abs_row_delta`: sum of `abs(reference_amount - target_amount)` across matched rows.
- `cancelling_error_detected`: `true` whenever `net_delta == 0` and `abs_row_delta > 0`
  (or two matched rows carry nonzero deltas of opposite sign that sum to zero).

Rows participating in a zero-sum opposite-sign delta record their
`cancelling_partner_keys` in the row verdict and proof artifact.

## Budgeted supplemental evidence acquisition

When `supplemental_pages` are declared (each with `page_id`, `path`, `sha256`,
`cost`, `firm`, and optional `scope_keys`), missing or stale rows in the
primary issuer export do not immediately abort reconciliation if `budget > 0`:

1. Rows already resolved by the primary export consume zero budget.
2. Only rows lacking a valid primary match (or carrying a flagged basis/conflict)
   become candidates for acquisition.
3. Each acquisition enforces `cost <= remaining_budget`, verifies the exact
   SHA-256 digest of the page bytes before parsing, and records the attempt
   (including cost and outcome) in `acquisition_log`.
4. The optional conformal budget policy (`dataforge.evidence.conformal_policy`)
   ranks candidate pages by lower-confidence resolution yield per unit cost
   and freezes optimistic routing on PSI drift or contradiction.
5. Exact duplicates never count twice; contradictory supplemental amounts
   across authorized pages hold the affected row (`contradictory_evidence`).

## Independent receiver proof (`invoice_evidence_proof_v2`)

Every `ready`, `applied`, or `staged` v2 receipt embeds an
`InvoiceEvidenceProof` (`invoice_evidence_proof_v2`) binding:

- `issuer`, `edition`, `currency`, `amount_basis`, `release_mode`
- `issuer_sha256`, `before_sha256`, `result_sha256` (and `held_sha256` when `row_scoped`)
- `supplemental_digests` mapping acquired `page_id` to lowercase SHA-256
- `repaired_keys`, `preserved_keys`, `held_keys` (pairwise disjoint, covering every target row)
- `cancelling_error_detected` and `net_delta` / `abs_row_delta` strings
- Optional `rule_applications` binding `rule_id` and `calibration_digest`
- Optional `active_rules` carrying the executable guarded rules the writer used
- Optional `reference_scores`, `live_scores`, and `psi_limit` so replay can
  reproduce PSI auto-suspension

A receiver verifies the proof via `dataforge attest verify-invoice` (or
`verify_invoice_evidence_proof`) using the original CSV, delivered CSV
(plus held sidecar CSV in `row_scoped` mode), authorized issuer export,
supplemental page bytes, out-of-band trusted digests, and — when the close
applied guarded rules — the same executable rules. Those rules travel in the
receipt proof; the receiver may also supply them with `--rules`. **Zero access
to the writer's private journal is required**. Verification fails closed if any
held row was silently modified, any digest mismatches, a rule-backed proof is
replayed without executable rules, supplied rules differ from the proof, or
the cancelling-total summary disagrees with the exact replay.
