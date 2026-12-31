# Recurring report recovery

Status: draft / experimental (development; aligned with docs/operator/support.json). Reference feeds are restricted to synthetic deployments.
Owner: unassigned (pending owner assignment)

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

## Standing authority

One activation may cover consecutive editions of one report. Bind the trusted
source key and stream, calendar, initial roster and publisher version, business
method, permitted series, write limits, lifetime, credentials and optional
coordination scope locally. A signed observation supplies facts and identifies
its original edition. It cannot change any of these permissions.

Recalculate cumulative corrections from that period's original. Compare the
answer with the last verified delivery. Check bounds against both. An unchanged
result may still need a subscriber import. Charge physical changes once and
retain the debit through recovery. New periods require the next calendar date
and a separately issued baseline. Refuse missing or forked links except for an
explicitly bounded replacement snapshot within the same period and baseline.

Persist intent before effects. On retries require matching operation identity,
immutable versions and a full recipient read. A later packet alone never proves
an earlier import. Recovery requires explicit confirmation of the latest
uncontested delivery with a shared predecessor. A retry verifies the restored
head. A changed or unrecognized successor requires investigation.

A later write or subscription catch-up that would reintroduce a previously
withdrawn value for the same key requires a local exception tied to that exact
signed observation. Detect this using the existing verified local snapshots
even after the withdrawn publisher version expires. A different supported
correction can proceed without that exception.

Acceptance includes issuer isolation, an exact preview before activation,
same-period revisions, a new reporting period with a delayed subscriber,
repeat polls, expiration during renewal, revocation, process termination at
publication and recovery boundaries, and full consumer comparisons under a
single activation. Record the workloads and storage substitutes separately
from live deployment and customer evaluation.
