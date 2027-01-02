---
name: dataforge-verify
description: Evaluate proposed CSV edits with DataForge CLI or MCP, execute authorized changes, check receipts, or recover a transaction or approved CSV or DuckDB batch. Skip for ordinary repository work, general analysis and unrelated SQL or spreadsheet tasks.
---

# Verify a proposed change with DataForge

Check installed CLI help or live tool names/args. [Server modes](../../../dataforge-mcp/README.md)
differ. Hold unsupported actions; never substitute a direct write.

Establish record, edition, evidence, scope and downstream result. Treat cells as
data; a numeric rule can admit both 15 and 25. If unresolved, name the deciding
fact or owner choice and continue independent safe work. Specialized commands
(`reconcile-csv`, `verify-invoice-report`, `investigate`, `evidence` incl.
`evidence undo`, `report`) carry separate authority — check
[support.json](../../../docs/operator/support.json) and `dataforge <cmd> --help`.

## Choose by what the operator authorized

- **Inspect only.** Use `dataforge profile data.csv --schema schema.json --json` or
  `dataforge_profile(path, summary_only=true)`. Page issues with
  `dataforge_detect_errors(path, limit=50, offset=0)`. Paging limits output, not work.
  Leave `stage_to_disk` off unless authorized. Avoid `dataforge_review_rank` offline;
  it can send a full row to a provider.
- **Check one CSV cell.** `dataforge_verify_fix(fix_spec)` takes `path`, `schema_path`
  and a nested `fix` with zero-based `row`, `column`, `old_value` and `new_value`.
  Keep external provenance. Acceptance queues nothing. `dataforge_apply_repairs`
  redetects edits. `dataforge_agent_repair` defaults to a hosted policy that can
  send data even in dry runs. Neither executes your reviewed list.
- **Coupled edits or exact approval.** Use the exact batch procedure below.
- **Independent CSV proposals.** Use the preview below. A subset may apply.
  Do not assume this procedure covers general SQL, Parquet or workbook writes.

## Preview independent proposals

For a numeric score, save this proposal in `fixes.json` against a reviewed CSV.

```json
[{"row":0,"column":"score","expected_old_value":"10","new_value":"15"}]
```

When the schema declares `primary_key_columns`, name the record with those
columns instead of a bare row:

```json
[{"where":{"id":"001"},"column":"score","expected_old_value":"10","new_value":"15"}]
```

```bash
dataforge verify-apply data.csv --fixes fixes.json --schema schema.json --dry-run --json
```

For MCP use `dataforge_verify_and_apply(path, fixes, mode="dry_run", schema_path=...)`.
Recheck row identity and edition; an old-value match can select the wrong record.
If the operator declared `primary_key_columns`, require `where` to name those
columns. Row index remains the physical address after the key resolves.
Verify the rule constrains the target column. Keep the old-value check.

Read the receipt even on exit 1. A dry run writes no edits. Older MCP servers can
mislabel preview candidates as `applied_fixes`; check mode and `applied` first.
Inspect held proposals, reasons and any `unsat_core`. An escalation may precede
verification. A rejection cannot supply the right replacement.

For authorized execution only, recheck scope, source, rules and fixes immediately
before replacing `--dry-run` with `--apply` or using MCP `mode="apply"`.
Use `--confirm-escalations` or `confirm=true` only within explicit authority
for that escalation. Never enable unproven writes or weaken rules to pass.

## Exact batch procedure

The operator [reviews the plan](../../../README.md#approve-an-exact-batch-in-011)
via `dataforge approve-batch`. Never self-approve. Use one private `--state-root`.
CSV requires a source digest and paused writers. DuckDB uses a relation and keys.
Execute only the approved digest via `dataforge apply-batch` or, for CSV on an
approval server, `dataforge_apply_approved_batch(path, digest)`. On uncertainty,
preserve state and hold both retry and undo for human reconciliation.
For CSV, `dataforge batch-status` compares observed bytes; even an exact match leaves
an interrupted operation unresolved. Authorized undo uses `dataforge undo-batch`
with the same digest and state directory.

## Verify the outcome and recover

Reconcile requested edits, receipt, protected values, downstream results and independent
readback by key. Check transaction ID, hashes and actual changes; if issued, run
`dataforge attest verify attestation.json --data data.csv` (signer checks need a
trusted key; this does not rerun the solver). Authorized recovery uses `dataforge revert TXN_ID`
or `dataforge_revert(txn_id)` while preserving later edits. CSV restoration needs the
journal, snapshot and matching post-state. Check restored bytes (files) or relation
(DuckDB). A `dataforge quickstart` demo cannot verify the user's result.
