# Reconcile a disposable invoice CSV against its issuer export

Status: experimental (aligned with docs/operator/support.json)
Owner: unassigned (pending owner assignment)

The operator authorizes one issuer edition for one target path. Reconciliation uses all target rows and changes only the `amount` field for an exact `(invoice_id, currency, revision)` match. The target's amount must be the gross invoice total in USD dollars. Amounts allow US thousands separators and up to two fractional digits. For equal quantities, the original field is preserved.

The UTF-8 issuer CSV carries `invoice_id,currency,revision,amount,issuer,edition,amount_basis`. Its issuer and edition must agree with the operator's authorization. Its amount basis must be `gross_total_usd_major`. If the target declares any of those three fields, every value in that column must agree with the authorization. Existing target columns and extra source records are allowed. The target's identities must be unique and every record must have exactly one matching source identity. Blank keys, repeated keys, different editions, contradictory evidence and unresolved target rows hold the whole file. Neither file supplies changes to identity fields.

Save the authorization inside a private operator directory. Keep the issuer CSV in that directory and the disposable target outside it. Authenticate the origin, edition, field and units with the issuer before selecting the SHA-256 of the issuer CSV's exact bytes. Use absolute resolved paths.

```json
{
  "version": "invoice_csv_reconciliation_v1",
  "authorization_id": "billing-export-2026-12-11-r2",
  "target": "/absolute/disposable/invoices.csv",
  "source": "/absolute/operator/issuer.csv",
  "source_sha256": "<64 lowercase hex characters>",
  "issuer": "billing-ledger",
  "edition": "2026-12-11-r2"
}
```

```sh
dataforge reconcile-csv /absolute/operator/authorization.json --state-root /absolute/operator
dataforge reconcile-csv /absolute/operator/authorization.json --state-root /absolute/operator --apply
dataforge batch-status APPROVED_DIGEST --state-root /absolute/operator
dataforge undo-batch APPROVED_DIGEST --state-root /absolute/operator
```

Preview returns `ready` with the affected keys when a correction is available. To bind apply to that preview, pass its `target_sha256` as `--expect-target-sha256`. An unattended invocation can apply directly to a newly read snapshot. A confirmation returns `confirmed`. An apply returns `applied` after reopening the target and comparing its bytes with the intended result. The receipt includes the before and result digests and a journal digest. Repeated apply against the recorded result returns the same journal digest. After undo use a fresh authorization ID. A `held` result includes a reason and, for record-level problems, the key. A report of `unresolved` with a journal digest requires the operator to check `batch-status` and the receiving data before continuing. Apply and undo require an exclusive or cooperating writer and a single operator state directory per target.

```sh
dataforge-mcp serve --allowed-root /absolute/disposable --approval-root /absolute/operator --invoice-authorization /absolute/operator/authorization.json
```

In this stdio session, `dataforge_reconcile_csv` accepts `mode` (`preview` or `apply`) and optionally `expected_target_sha256`. The server loads the local authorization at startup. Restart it to change the authorization. The caller cannot select paths, identity columns, or values through this tool. Keep the operator directory outside the caller's allowed roots and restrict the caller's direct filesystem access. Run undo through the operator CLI. This procedure assumes the operator's designated source is authoritative for the target's use, and verifies the designated edition's bytes. Check freshness against the issuer before authorizing a new edition.

Generic CSV reference writes against exports with more than two columns require explicit `--gazetteer-key` and `--gazetteer-value` options or their MCP list arguments. Those general tools evaluate independent proposals. Use reconciliation to require a complete, amount-only decision and preserve untouched CSV tokens and records.

### Verify an applied repair at the receiver

Save the JSON result from the CLI or MCP when it reports `applied`. Its
`invoice_proof` binds the issuer edition, the original and result digests, and
the changed invoice keys. Give the receiver the original CSV, the corrected CSV,
and the authorized issuer export. Obtain the issuer digest from the operator
through a separate trusted channel.

```sh
dataforge attest verify-invoice receipt.json --before original.csv --data received.csv --issuer-export issuer.csv --expect-issuer-sha256 ISSUER_SHA256
```

Verification reconstructs the authorized amount changes and compares the exact
result bytes, including untouched fields. It uses the receiver's supplied files
and can run without access to the writer's private journal. Use the original
operator-designated input and issuer evidence for the replay.

For a closed invoice population and separate recipient readback, use [invoice report verification](SPEC_invoice_report.md).
