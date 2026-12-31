# Reference

## CLI

<!-- GEN:CLI:START -->
All **23** registered CLI entrypoints (derived from `dataforge/cli/__init__.py` and `docs/operator/support.json`):

| Command | Kind | Status | Edition / Effect | Caller summary | Recovery |
| --- | --- | --- | --- | --- | --- |
| `dataforge apply-batch` | command | `qualified` | `exact` | record_approval, execute_approved_batch | undo-batch with matching post-state, hold unknown CSV outcome |
| `dataforge approve-batch` | command | `qualified` | `exact` | record_approval, execute_approved_batch | undo-batch with matching post-state, hold unknown CSV outcome |
| `dataforge attest` | group | `experimental` | `inspection` | read_csv, attest verify, schema init and constraint review | discard drafts, keep original |
| `dataforge audit` | command | `qualified` | `audit` | verify_transaction_log, revert_transaction | hold interrupted writes, preserve v1 verdict |
| `dataforge batch-status` | command | `qualified` | `exact` | record_approval, execute_approved_batch | undo-batch with matching post-state, hold unknown CSV outcome |
| `dataforge bench` | command | `qualified` | `demo` | installed CLI journeys.py | revert a matching watch apply; discard disposable demo state |
| `dataforge calibrate` | command | `deferred` | `surfaces` | optional agents, interactive review, demos, models, training and registry utilities | do not operate |
| `dataforge constraints` | group | `experimental` | `inspection` | read_csv, attest verify, schema init and constraint review | discard drafts, keep original |
| `dataforge evidence` | group | `experimental` | `dispatch-evidence-v1` | dataforge.evidence with the standing extra | evidence status and undo with a verified receipt head, quarantine interrupted operations |
| `dataforge investigate` | group | `experimental` | `dispatch-inquiry-v2` | dataforge.evidence.inquiry with the standing extra and optional chain forecasts or paired final requests | replay without new reads, evidence status and guarded undo, quarantine uncertain operations |
| `dataforge measure-on-my-table` | command | `deferred` | `surfaces` | optional agents, interactive review, demos, models, training and registry utilities | do not operate |
| `dataforge profile` | command | `experimental` | `inspection` | read_csv, attest verify, schema init and constraint review | discard drafts, keep original |
| `dataforge quickstart` | command | `qualified` | `demo` | installed CLI journeys.py | revert a matching watch apply; discard disposable demo state |
| `dataforge reconcile-csv` | command | `experimental` | `invoice` | optional stdio dataforge_reconcile_csv and dataforge_verify_invoice_report | guarded undo-batch for CSV, withhold mismatched report |
| `dataforge release` | group | `deferred` | `surfaces` | optional agents, interactive review, demos, models, training and registry utilities | do not operate |
| `dataforge repair` | command | `qualified` | `core` | run_repair_pipeline, verify_and_apply, apply_transaction | revert a matching version or hold |
| `dataforge report` | group | `experimental` | `v2` | dataforge report autonomous understand, reporting-engine v2-discover v2-follow v2-rules v2-explain v2-changes | authorized corrective edition, never reverse a business action |
| `dataforge revert` | command | `qualified` | `audit` | verify_transaction_log, revert_transaction | hold interrupted writes, preserve v1 verdict |
| `dataforge schema` | group | `experimental` | `inspection` | read_csv, attest verify, schema init and constraint review | discard drafts, keep original |
| `dataforge undo-batch` | command | `qualified` | `exact` | record_approval, execute_approved_batch | undo-batch with matching post-state, hold unknown CSV outcome |
| `dataforge verify-apply` | command | `qualified` | `core` | run_repair_pipeline, verify_and_apply, apply_transaction | revert a matching version or hold |
| `dataforge verify-invoice-report` | command | `experimental` | `invoice` | optional stdio dataforge_reconcile_csv and dataforge_verify_invoice_report | guarded undo-batch for CSV, withhold mismatched report |
| `dataforge watch` | command | `qualified` | `demo` | installed CLI journeys.py | revert a matching watch apply; discard disposable demo state |

**`dataforge repair` exit codes (observed runtime behavior in `dataforge/cli/repair.py`):**

- `0` — fixes were produced (dry-run or applied).
- `1` — no fixes were produced (clean input, held/refused fixes, or `--apply` where `not result.receipt.applied`, including non-JSON `--apply` even if `result.fixes` is non-empty).
- `2` — usage, argument, validation, or non-apply runtime error.
<!-- GEN:CLI:END -->

## Normative attestation checks

<!-- GEN:NORMATIVE_CHECKS:START -->
All **13** normative attestation checks (derived from `dataforge/attestation/__init__.py::NORMATIVE_CHECKS` and `specs/SPEC_repair_attestation.md` §7):

| # | Check | Summary |
| --- | --- | --- |
| 1 | `envelope_recognised` | `_type` and `predicateType` are exactly the expected URIs. |
| 2 | `version_recognised` | `attestation_version` is `"1"`. |
| 3 | `schema_complete` | every required field present and well-typed. |
| 4 | `vocabulary_closed` | every enum value is a member of its published set. |
| 5 | `subject_matches_post_state` | **every** entry in `subject` carries the expected digest: `post.digest` when `applied`, `source.digest` otherwise. |
| 6 | `data_identity` | SHA-256 of the supplied bytes equals **the same digest check 5 expects**: `post.digest` when `applied`, `source.digest` otherwise. |
| 7 | `reversibility_complete` | `applied` implies `reversible`, `txn_id`, `revert_command`. |
| 8 | `verdicts_accepting` | **two branches, and both are normative.** When `applied`: verifier is `accept`, safety is `allow`, **and** `independent_verification` is not `disagreed`. |
| 9 | `strength_is_earned` | for every fix, the recorded strength must not exceed the derived one. |
| 10 | `constraints_present` | a fix whose `proven` strength is **earned only through column authority** — that is, `derived(fix) == "proven"` while `fix.provenance` is not in `TRUSTED_PROVENANCE` — requires non-empty embedded `authority.constraints`. |
| 11 | `signature` | when signed, DSSE verification against a supplied public key. |
| 12 | `witness_is_coherent` | **added to this document 2026-09-16.** It shipped in both implementations from 2026-08-29 and was documented only in the JSON Schema's `witness` description, so this list said eleven while both verifiers ran twelve. |
| 13 | `authority_is_entailed` | **added 2026-09-16.** `authority.authoritative_columns` must equal `authoritative(authority.premise)` under §6.4.2's rule, recomputed by the verifier from the embedded premise. |
<!-- GEN:NORMATIVE_CHECKS:END -->

## Public modules

| Module | Purpose |
| --- | --- |
| `dataforge.detectors` | Detector registry and detector implementations |
| `dataforge.repairers` | Deterministic repair proposal generation |
| `dataforge.safety` | Constitution-backed repair policy |
| `dataforge.verifier` | SMT-backed repair verification |
| `dataforge.transactions` | Hash-chained journals, snapshots, audit, and revert |
| `dataforge.env` | OpenEnv-compatible environment |
| `dataforge.causal` | Causal DAG and root-cause utilities |
| `dataforge.bench` | Benchmark runners, metrics, and reports |

## Version support

<!-- GEN:VERSION:START -->
DataForge `0.1.6` requires Python `>=3.11,<3.13` (declared in `pyproject.toml`).
The core package is intentionally separate from playground, training, and model-demo dependencies.
<!-- GEN:VERSION:END -->
