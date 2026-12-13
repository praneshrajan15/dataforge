# Recurring report recovery

Status • development. Reference feeds are restricted to synthetic deployments.

A report is a complete CSV keyed by series and period. A publisher supplies an
independent roster and grants changes to specific existing integer cells. Signed
off formulae refer to source identifiers, never SQL supplied by the coordinator.
Protect every other cell and the order of records. Ambiguous inputs, stale
authority, a changed source, missing coverage or failed independent verification
hold the entire operation. A dated archive is separate from the current edition.

The reference workflow loads a pinned revision into PostgreSQL, promotes a
complete staged version in one transaction, then queries the ordinary consumer
view with a SELECT-only role. Compare every observation and the version, including
on a later refresh. A replay with the same operation identifier and different
intent fails. A version conflict cannot silently replace a newer import. Keep
publication and import statuses distinct. Verify restoration at both boundaries.

Acceptance includes the two public histories described in the fixture manifest,
a same-total wrong-key counterexample, conflicting corrections, protected values,
an incomplete input window, stale readers, idempotent retry, restoration, and an
independently implemented SQL procedure under identical source and access limits.
Public data and invented carrier formats are development material only.
