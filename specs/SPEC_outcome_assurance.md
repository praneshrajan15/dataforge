# Synthetic recipient assurance

Status: draft / experimental (aligned with docs/operator/support.json)
Owner: unassigned (pending owner assignment)

This development contract runs only in the disposable GitHub-hosted lab. The
existing command group selects the new protocol for a provisioned workspace
under `/tmp/assurance`. Other supported standing installations retain their
existing interface. The standing extra supplies all Python dependencies.

## Using the command group

* `dataforge report autonomous activate WORKSPACE` validates and pins the
  signed mandate before the first publication. It cannot increase its limits.
* `follow WORKSPACE` monitors signed history. Restart it after interruption.
  The optional `--once` performs one sweep using the same durable queue.
* `coverage WORKSPACE` compares independently available history, the owner
  schedule and recipient observations. An unswept correction can be missing.
* `status WORKSPACE` includes pending work and evidence gaps. A complete
  history can include late deliveries and unresolved business facts.
* `discover WORKSPACE` inspects available materials. `explain WORKSPACE`
  includes feasible alternatives and the smallest set of component identities
  needed to decide the exact amounts.
* `impact WORKSPACE` compares prior decisions to the conclusions supported at
  each revision. No decision is issued, reversed or communicated.
* `verify WORKSPACE` checks receiver and observer signatures, predecessor
  continuity, scope and recomputed values. Review the JSON coverage and missing
  fields. Process success alone is insufficient.

## Investigation workspaces

The hosted launcher reserves names beginning with `inquiry` under
`/tmp/assurance` for installations with signed register access. Activate once.
Only `follow` can request new register observations. A single sweep can return
with an outstanding request. Run the continuous worker to accept the signed
answer and select any further reads. Keep the same database after a restart.

Use `discover` to read the available registers and conditional dependencies.
Use `explain` to inspect observations, the remaining alternatives and the
smallest set of facts that distinguishes amounts. A fact can be needed for
certainty and still be unavailable or outside the grant. Check `limitations`
before interpreting `smallest_outstanding`.

The worker considers at most eight components and eight binary predicates.
It maximizes guaranteed prior conclusions by deadline, then exact successor
amounts, then minimizes worst-case cost and read count. A conditional rule
chooses between two approved alternatives using the observed predicate.
Outputs describe the issued rules and the admitted evidence at that edition.

In `status` and `coverage`, each required row lists revision, reader, deadline
and observed time. The separate `assessments` list contains individual decision
deadlines and overdue flags. Complete reader coverage can include a correct
interval with no exact amount. `verify` replays the retained evidence and the
strategy certificate in a read-only transaction. An unknown result or a missing
observation must remain open.

## Data and delivery

The owner specifies business time, known prior decisions, permitted successors,
the field dictionary, supported surfaces, calendar, deadlines, trust roots and
rights. The publisher supplies signed discovery links and historical versions.
A separately named component can be assigned once. An identified group moves
together. Only exact monetary conversions and the approved flag meanings are
admitted. Unsupported, inconsistent or absent evidence cannot justify a number.

A recipient stores supported totals, lower and upper limits, uniquely determined
amounts and decision assessments. The archive records each revision. The
dashboard advances only to the latest eligible revision. Historical impact
assessments remain immutable. A withdrawal changes current conclusions while
retaining the evidence of prior reads.

SQL, XLSX and CSV are bounded synthetic adapters. Calc reopens recalculated XLSX
copies. The receiver and witness have separate database privileges and signing
keys unavailable to the worker. This setup cannot certify an external dashboard,
live job scheduler, production identity system or native desktop Excel.
