# Verify a disposable invoice report at delivery

Status: experimental (aligned with docs/operator/support.json)
Owner: unassigned (pending owner assignment)

Use this workflow to verify the invoice population and gross USD amounts of a
closed report, then check the copy the recipient actually uses. The operator
authorizes a single seller, report scope, edition and cutoff. The issuer export
supplies the amounts. A separately produced issuance register supplies the
invoice identities that belong to the report.

## Authorize the report

Keep the contract, issuer CSV and register in a private operator directory.
Use distinct local files for the staged and recipient CSVs outside that directory.
Use absolute resolved paths. Verify the origin and scope of each source before
pinning its exact SHA-256 digest. Obtain the register through the issuing process
independently of the amount export and report. A digest establishes which bytes
were authorized. The operator establishes the provenance of those bytes.

```json
{
  "version": "invoice_csv_report_v1",
  "report_id": "november-close",
  "scope": "full_period",
  "issuer": "legal-seller-a",
  "edition": "E2",
  "period_start": "2026-11-01",
  "period_end": "2026-12-01",
  "cutoff": "2026-12-01T03:00:00+05:30",
  "amount_basis": "gross_total_usd_major",
  "staged": "/absolute/disposable/staged.csv",
  "recipient": "/absolute/disposable/received.csv",
  "source": "/absolute/operator/issuer.csv",
  "source_sha256": "<64 lowercase hex characters>",
  "register": "/absolute/operator/register.json",
  "register_sha256": "<64 lowercase hex characters>"
}
```

`period_start` is inclusive and `period_end` is exclusive. Use an RFC 3339 cutoff
with an explicit UTC offset and a local date at or after `period_end`. Use
`scope: "selection"` and a distinct `report_id` for an authorized selection.
Use the seller's invoice namespace as `issuer` and its authorized export revision
as `edition`. The register declares the same `report_id`, `scope`, `issuer`, `edition`,
`period_start`, `period_end` and `cutoff`. It also declares a named `producer`,
`closed: true` and a `members` array of objects with `invoice_id`, `currency`
and `revision`. The closed register must list exactly one revision of each
invoice. For a genuinely empty report, the producer declares `members: []`
and the staged and recipient CSVs contain the headers only.

Each amount CSV has UTF-8 headers `invoice_id,currency,revision,amount,issuer,edition,amount_basis`.
Each row declares the authorized issuer and edition and uses
`gross_total_usd_major`. Amounts follow the same format as the existing
reconciliation command. A larger issuer export may include invoices outside
the report. The register determines which keys the staged and recipient files
must contain. DataForge compares exact invoice identities and decimal amounts.

## Check staging and delivery

```sh
dataforge verify-invoice-report /absolute/operator/report.json --state-root /absolute/operator
dataforge verify-invoice-report /absolute/operator/report.json --state-root /absolute/operator --phase delivered --expect-stage-token STAGE_TOKEN
```

`ready_for_delivery` returns the stage token. Save it, deliver the staged bytes
through the normal copy or refresh procedure, then verify the recipient using
that token. `verified_delivery` identifies the observed recipient digest and
lists the invoice keys with gross amounts of at least 1,000 USD as read from
that copy. The token binds the staged bytes and authorized evidence. The receipt
applies to the fields and bytes observed in that call. Use stable snapshots or
coordinate with the writer, and recheck after a refresh or evidence change.

For `repair_required`, review the witnessed amount differences. Use the
separately authorized `reconcile-csv` command against the staged digest returned
by verification, then check staging again. Follow the reconciliation procedure
for byte-exact undo, refresh the recipient if appropriate, and verify the new
delivery. For a `held` result, resolve the reported contradiction. For
`unverified`, restore the required evidence and retry. A verified receipt
establishes agreement with the owner's authorized closed register and issuer
amounts. Completeness of the underlying issuance process depends on the
register's producer. [Amount reconciliation](SPEC_invoice_reconciliation.md)

```sh
dataforge-mcp serve --allowed-root /absolute/disposable --approval-root /absolute/operator --invoice-report-authorization /absolute/operator/report.json
```

The local stdio tool `dataforge_verify_invoice_report` takes `phase` and, for
delivery, `expected_stage_token`. The server loads the operator's contract on
startup and rereads that same contract path on each call. Restrict the caller's
filesystem access to preserve the private evidence boundary.

## Reproduce the synthetic close trial

The invoice reconciliation workflow runs a paired DataForge and SQLite trial
from the candidate packages. Each arm gets the same simulated issuance events,
issuer export, staged CSV, and recipient snapshots. A separate query checks the
register against issuance, revision, cutoff, and cancellation events. The
trial checks stale delivery, refresh, and byte-exact restoration of both copies.
The workflow artifact `invoice-close.json` records the control outcomes,
scripted actions, and hosted elapsed time for each arm.

Both arms use the exact-byte delivery policy above. The artifact also counts
an equivalent CSV that holds solely because the recipient changed its line
endings. The timing covers automated work on disposable files. Register
procurement, human intervention time, and shared production storage require
separate observations.
