# DataForge reporting engine

This development package runs only in the disposable synthetic reporting lab.
Build it from this directory with Python 3.11 or 3.12. Install the workbook
extra for XLSX. The lab supplies PostgreSQL, LibreOffice Calc, Python UNO,
signed fixtures and a separate local account for each service.

`reporting-engine activate /tmp/report-lab/demoengine` records one signed
mandate before publication. Use `follow` with the same workspace to reconcile
and process new editions. Use `--once` for a single pass. Read-only commands
include `discover`, `explain`, `impact`, `coverage`, `status` and `verify`.
The DataForge host exposes the same actions under `dataforge report autonomous`
when this package is installed.

The supported family uses two chronologically ordered dates, integral amounts
in units or hundredths, one effective date and a possible exemption. Reports
include ranges when permitted interpretations disagree. A range does not
authorize treating either endpoint as a settled amount. A complete reader
history may include such ranges and overdue observations.

See the rule discovery workflow for the isolated setup and independent reader
checks. The experiment does not accept live service endpoints or customer data.

## Closed invoice admission

The lab owner can sign an offline invoice mandate with
`"interpretation": "invoice-closed-v1"` and an empty glossary. This authorizes
per-key bounds and attests that the signed edition lists every applicable
control. A cutoff notice must say `The adjustment is effective from YYYY-MM-DD.`
An optional second notice says `Use the invoice date for this adjustment.`
or `The settlement date governs the adjustment.` An office closure in the
form `For reference only. Office closed on Sundays.` may name any weekday.
Each notice occupies a whole fragment. An unknown attachment, a qualification
or conflicting directives place the edition on hold. Missing documents that
the publisher never lists remain outside this guarantee.

At submission, recipient admission and verification, a separate checker tests
all supported bindings, scales and adjustment laws against signed inputs.
History must identify one physical binding. Missing event evidence keeps both
chronologies when history allows them, even if they give the same number today.
The smallest proof names the sorted `historical_keys` in addition to the
proposal's rules, citations, values and any distinguishing example and question.
The recipient rechecks dependencies under the publication lock.

Legacy mandates without the interpretation field retain the earlier synthetic
protocol. That path checks arithmetic for declared branches and may expose an
omitted interpretation before the external judge checks it. Unknown protocol
values fail closed. Neither protocol extends authority beyond the hosted lab.

## Service reports

In the isolated installation, `reporting-engine propose /tmp/report-lab/demoengine`
reads one JSON snapshot on standard input. The embedded command is
`dataforge report autonomous propose /tmp/report-lab/demoengine`. Both return
a request for evidence, a hold, or possible values and their joint proof.
The proposal has no write authority. The service workflow installs a separate
PostgreSQL registry and runs the recipient under a different account.

Each synthetic edition supplies a complete roster, possible predecessor links,
prior assessments, optional policy constraints and adjudicated examples.
The worker tests 54 combinations. The population may cover overlap, closing
membership or entry. A flagged episode may count unconditionally, be excluded
or require continuity. The permitted interruption is zero, two or 99 ticks.
Starts count distinct units or sites with a qualifying new episode.
Rates use integer basis points rounded down after counting distinct eligible
keys. A zero denominator yields null. The lab bounds each roster at six
units and three predecessors. One predecessor can continue into one unit and
each unit has at most one predecessor. Split ownership and missing coverage
outside this contract need new authority.

For each prior assessment, 1 means the result would change and 0 means it
would stand. Multiple possibilities leave the decision unresolved. A null
is undefined. No assessment executes an operational decision. Keep the
proof alongside the cells because combinations of cell values can be
impossible. The read-only `reporting_engine.review.explain` function takes
the pinned grant digest, signed mandate, final snapshot, proposed proof,
signed receipt and observer packet. It returns deadlines and zero-based
indexes into the retained worlds for each possible value. The detached
service replay also checks the complete calendar and original evidence reads.

The lab supervisor supplies the publication clock, restart schedule and
scoped transport. Worker processes see one current snapshot at a time.
The reported deadlines measure simulated time. The two service populations
and practice cases use a typed format with known roles. They do not establish
unrestricted interpretation of arbitrary business documents.
