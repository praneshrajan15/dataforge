# Repair a full invoice report under one authorization

Use this command when the amount correction is part of a decision to close an
entire report. The operator provides an independent issuance history, the closed
register, and the issuer's amounts. The agent gets authority to change only
the listed gross USD amount fields in the disposable staged file.

## Operator evidence

Build the [full-period report contract](SPEC_invoice_report.md) with separate
staged and recipient copies and privately held amount and register evidence.
In the same private operator directory, record:

```json
{
  "version": "invoice_report_repair_v1",
  "authorization_id": "billing-close-e2",
  "report": "/absolute/private/report.json",
  "report_sha256": "<sha256 of report.json>",
  "events": "/absolute/private/events.json",
  "events_sha256": "<sha256 of events.json>",
  "allowed_keys": [{"invoice_id":"I04","currency":"USD","revision":"R7"}]
}
```

An events file is an array of records such as:

```json
[
  {"key":["I04","USD","R6"],"issuer":"ledger","action":"issued","effective_at":"2026-11-28T10:00:00Z"},
  {"key":["I04","USD","R7"],"issuer":"ledger","action":"revised","effective_at":"2026-11-29T10:00:00Z"}
]
```

For the authorized seller, supply the issue and any revision or void for each
relevant invoice. Original issue dates determine inclusion in the reporting
period, using the cutoff's offset. Events at or after the cutoff are excluded.
Before the cutoff, the latest revision is used and voided invoices are omitted.
A tied timestamp for the same invoice, invalid lifecycle, duplicate permission,
or incompatible currency prevents the write. An empty authorized history,
register and report can confirm a genuinely empty period.

The operator obtains and authenticates the history independently of the report
and issuer amount export. A digest fixes the bytes used for a decision. The
operator remains responsible for the freshness and completeness of the source
system, including cases where every supplied source shares an omission.
Use stable snapshots and cooperating writers with one private state directory.

## Preview, apply and check delivery

```sh
dataforge reconcile-invoice-report /absolute/private/repair.json --state-root /absolute/private
dataforge reconcile-invoice-report /absolute/private/repair.json --state-root /absolute/private --apply --expect-preview-token PREVIEW_TOKEN
dataforge reconcile-invoice-report /absolute/private/repair.json --state-root /absolute/private --expect-stage-token STAGE_TOKEN
```

A `ready` preview includes proposed keys and a preview token bound to the
operator authorization and the staged bytes. Unknown membership or any
unauthorized correction holds the whole operation. An `applied` receipt
identifies the verified staged write and its journal. Repeating an applied
operation with the same valid token reports the existing result. For an
`unresolved` write, preserve the files and use `batch-status` as described
in the [standalone reconciliation guide](SPEC_invoice_reconciliation.md).

Once all amounts agree, preview again to obtain the `confirmed` stage token.
Publish or refresh by the ordinary route. The delivery command reopens the
separate CSV and returns `verified_delivery` with its observed digest and
the $1,000 review queue. The whole-report stage token is scoped to this
authorization. Use it only with this command or its associated MCP tools.
A downstream import can lag that CSV. Query the actual receiving application
before closing a downstream decision.

Use `undo-batch` with the journal digest for guarded, byte-identical recovery
of staging. Refresh the recipient separately where appropriate and verify
recovery there. After undo, review a fresh repair authorization before applying.

## Give the agent only these tools

```sh
dataforge-mcp serve --allowed-root /absolute/disposable --approval-root /absolute/private --invoice-report-repair /absolute/private/repair.json
```

This local stdio mode exposes `dataforge_reconcile_invoice_report` (preview,
or apply with `expected_preview_token`) and `dataforge_verify_invoice_report`
(read delivery with `expected_stage_token`). Keep the agent's direct filesystem
access outside the private state and restrict alternative write access to the
configured report. The operator retains recovery and can still use the
existing standalone tools in a separately authorized workflow.
