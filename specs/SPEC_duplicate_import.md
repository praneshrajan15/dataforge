# One purchase on two devices

**12 December 2026 · Reproducible application experiment**

Two clients independently download one $30 purchase against a $100 balance.
One splits the charge between Food ($20) and General ($10). The other adds
“Weekend shop”. After sync the account shows $40. In the second experiment
the person adding the note also picks Orchard Market in the payee editor.
The bank still calls the merchant Corner Store.

## Try it

Open [the replay](../playground/web/public/recovery/index.html) in a browser from
this checkout. It works offline. Preview the corrected payee, undo it, then
choose **Unverified split line**. The same two purchases now require review.
Switch which transaction ID sorts first and compare the linked jobs. The order of two
independent edits carries no authority. The example illustrates this by changing
the timeline while keeping the same decision input.

The engineering view downloads the chosen CLI input and the original v1 receipts.
With this checkout installed, run the following on a downloaded example.

```sh
dataforge inspect-duplicate-import snapshot.json
```

Exit 0 means `keep` or `repair`. Exit 1 means `hold`, including malformed input.
All amounts are integer USD cents. This command has no write capability.
The Playground service offers `GET /api/duplicate-import` with fixed scenario
and ordering choices. The page labels live evaluations and recorded examples.
There is no connection to an external budget.

## When the parent row passes and the account screen fails

The [browser driver](../scripts/ci/actual/payee.mjs) chose an existing
payee in Actual, declined a separate directory change and checked the cell
and the local ID. It recorded intent before either decision ran. The bank
response and the v1 input remained unchanged. On sync, both clients could
see the correction on the row that v1 proposed removing.

The table covers two ID orders per procedure on Actual
`dff38379a67656f77bbd36adb255bf80c5485a68`. Every row ended with one
purchase, $70, both categories and the note. These are separate executions
of one constructed incident. “Screen” checks the purchase and both lines.

| Procedure | Stored parent | Both stored lines | Screen shows selected name |
|---|---|---|---:|
| Original v1 | Corner Store | Corner Store | 0/2 |
| Native Merge keeping the edited parent | Orchard Market | Corner Store | 0/2 |
| Python or DataForge changing the parent only | Orchard Market | Corner Store | 0/2 each |
| Merge then correct both lines | Orchard Market | Orchard Market | 2/2 |
| Python or DataForge changing parent and inherited lines | Orchard Market | Orchard Market | 2/2 each |

The [first run](https://github.com/praneshrajan15/dataforge/actions/runs/48996748531)
failed the screen check on all six parent-only base jobs. In the
[second run](https://github.com/praneshrajan15/dataforge/actions/runs/48997528780)
the informed native procedure used two operations. The other two procedures
used one native batch each. A script supplied the pair and the correction.
No operator time was measured. The v1 control passes its regression check
only when it reproduces the loss. Neither run passed the whole storage matrix.

Each procedure ran against its own fresh budget. The harness exercised
stale input, retry without another write, a later edit blocking undo,
native undo, reapplication, two reopened clients, a fresh third client,
and another download. It compared database views and the grouped API on all
three, then inspected one account screen. This is a controlled two-writer
experiment. A check followed by a batch cannot exclude another writer
between those calls. The harness supplies no production transaction guarantee.

### Inspect the failed result

Run `python -m scripts.ci.actual.payee_evidence` from the checkout with
the standard library. It reads [18 archived traces](../tests/fixtures/duplicate_import/payee)
and checks the table used by the replay. For example, compare the
[first attempt](../tests/fixtures/duplicate_import/payee/48996748531/dataforge-first-base.json)
with the [line correction](../tests/fixtures/duplicate_import/payee/48997528780/dataforge-first-base.json).
Find `payee evidence`, `C replay` and `account screen` in that order.
For each run, `anchors.json` stores job IDs, conclusions and digests
from the capture logs. Checking the chain detects a changed observation
against those anchors. It cannot authenticate a dishonest recorder.

The [shared checks](../scripts/ci/actual/payee_evidence.py) reconstruct the
observed discrepancy even for failed jobs. The stricter
[v2 grader](../scripts/ci/actual/payee_readback.py) also verifies the new
inheritance event, proposed edits, preserved fields, order, guards and
recovery on the second set. The earlier captures lack that event.
The [hosted workflow](../.github/workflows/payee-recovery.yml) pins the
application and includes separate December OPFS and default-storage jobs.
The two December OPFS captures are additional single-order checks, one before
and one after. The command separately verifies a nineteenth trace, the
[default backend](../tests/fixtures/duplicate_import/payee/48999388728/dataforge-last-default.json)
from a [repeat with ten successful checks](https://github.com/praneshrajan15/dataforge/actions/runs/48999388728).

An [earlier cold reopen](https://github.com/praneshrajan15/dataforge/actions/runs/48998384989/job/150708949194)
failed to load the IndexedDB worker on both clients. The
[pinned server](https://github.com/actualbudget/actual/blob/50f3cd0c43cf728ea6d3902bc0b71db97b7cd237/packages/sync-server/src/app.ts)
limits requests to 500 per minute and [Playwright routing](https://playwright.dev/docs/api/class-browsercontext#browser-context-route)
disables the HTTP cache. In the [paced job](https://github.com/praneshrajan15/dataforge/actions/runs/48999388728/job/150712215008)
the last response on B showed 96 remaining. After a 61-second wait before
reopening, the worker fetched successfully on both clients. Both reopened
their original storage profiles. Only C downloaded a fresh budget. The failed
capture lacks an HTTP status, so the original cause remains an inference.

### What v2 can decide

`actual_pair_v1` covers classification and note. It rejects v2 payee
fields. `actual_pair_v2` separates the provider description, original
local identity, current identity, explicit choice and the original assignment
of each inherited line. The caller must establish a complete history and
authenticate it. Equal visible names alone cannot establish inheritance.
Omit a line with an independent edit and the decision holds. Missing origins,
an unexplained reassignment, an ambiguous rename or competing choices also
block automatic repair. The inspector never edits the directory or a budget.
The preview uses fixed samples. The bulk deletion path accepts only its
original unedited v1 cases.

On the [hosted decision run](https://github.com/praneshrajan15/dataforge/actions/runs/48998834485)
both implementations matched the [expected decisions and exact proposals](../tests/fixtures/duplicate_import/payee-comparison.json).
Each produced 256 repairs, 128 keeps and 640 holds. The generator crossed
64 seeds with 16 histories, from two to 32 split lines. These related
variants test a bounded contract. They supply no estimate of field accuracy.
One timed pass including the same parser took 88 ms for ordinary Python
and 815 ms for DataForge. The latter includes its solver, safety checks
and receipt. Neither time includes evidence capture, review or application I/O.

## Original experiment with the split and note only

In [five hosted browser jobs](https://github.com/praneshrajan15/dataforge/actions/runs/48949444755)
the draft upstream correction restored $70 while discarding one of these edits.
Which edit survived depended on ID order.

The [December report](https://github.com/actualbudget/actual/issues/9860) describes
26 duplicate pairs in three accounts. The split and note are our synthetic
stress case. Their loss was not reported by that operator. The harness uses
two separate Chromium storage profiles, a local Actual sync server and a
synthetic posted USD feed at the SimpleFIN response boundary. It exercises
the automatic scheduler and native import path. This differs from the reported
Electron and browser combination. The original provider is unknown.

| Revision or procedure | Balance | Split | Note |
|---|---:|---|---|
| Uncorrected race on the comparison base | $40 | On one row | On the other |
| [Draft correction](https://github.com/actualbudget/actual/pull/9866/files) with split ID first | $70 | Preserved | Lost |
| Draft correction with note ID first | $70 | Lost | Preserved |
| [Native Merge](https://actualbudget.org/docs/transactions/merging/) on a selected pair | $70 | Preserved | Preserved |
| Ordinary Python policy with import records | $70 | Preserved | Preserved |
| DataForge with import records | $70 | Preserved | Preserved |

Each automated policy used the same isolated mutation adapter. The adapter
checks both clients, issues a native batch, compares the complete active
transaction list and tests a no-op retry. A later edit must block apply or
recovery. Native Undo restores the original duplicate state before the next
procedure. Only the final DataForge state is tested across reopening, a
third reader and another import. The account view displays 70.00, both
categories and the note. Human review time was not measured.

The matrix covers Actual 26.11.0, 26.12.0, the draft's base and both ID
orderings at its pinned commit. The [workflow](../.github/workflows/actual-recovery.yml)
provides full revisions. The December release failed to reload its default
storage worker in [an earlier run](https://github.com/praneshrajan15/dataforge/actions/runs/48948402746/job/150549584224).
The successful December job explicitly requested OPFS. No default-backend
result is claimed for that release.

A separate single-writer control cleared a bank memo. Another import put
it back on the same row and propagated it to the peer. A successful write
alone would have missed this behavior.

The [editor control](https://github.com/praneshrajan15/dataforge/actions/runs/48949729452/job/150553824541)
downloaded the same $1 purchase on the second device after the first row had
synchronized. One row remained. Selecting Duplicate in the editor created a
new row with the same imported ID and byte-identical raw bank response. The
new row was uncleared and the original was cleared. Undo restored the
original register. The simpler ID and raw-data test cannot distinguish this
intentional copy. These histories were distinguishable using additional fields.

## What authorizes a proposal

A posted purchase is scoped to a stable connection, account and provider
transaction ID. Dates, amount, currency and payee must agree. Protected rows,
changed links, missing evidence, inconsistent splits and incompatible edits
stay on hold. An intentionally cleared provider memo also stays on hold.

The historical projection admits both a repeated download and an intentional
copy carrying the bank fields. The decision returns both explanations.
The captured change log verifies separate writers. It does not certify what
the user intended. This result concerns the information admitted by this
evaluator. It does not establish that recovery from every possible Actual
history is impossible.

For the second track the fixture records both provider responses, local
identities and initial annotations before editing. Given those origins, the
supported model keeps the single classified parent and its children, transfers
a compatible note and removes only the other flat parent. For equivalent flat
rows the ID is a tie-breaker. An independent Z3 query checks that another
allowed projection cannot change the surviving annotation or classification.
The safety filter checks the proposed cell changes. Neither the solver nor
the CLI authenticates a supplied snapshot.

This is a closed experiment with two known writers. The adapter relies on
controlled synchronization and native in-session Undo. It cannot exclude
an offline writer, guarantee a distributed atomic commit or recover a lost
undo stack after an arbitrary process crash. It is unsuitable for production
writes. No bank access, real account files or uploaded data are required.

## Scale and the alternative

The [registered cases](../scripts/ci/actual/cases.json) freeze the expected
outcomes. The [comparison](../tests/fixtures/duplicate_import/comparison.json)
uses deterministic generated variations, including order permutations,
new splits, conflicting annotations and changed amounts. Each implementation
receives the same records without labels. The variations are synthetic and
repeat case families. They are not an independent sample of financial errors.

| 1,000 engine inputs | Repairs | Keep | Hold | Ordinary | DataForge |
|---|---:|---:|---:|---:|---:|
| Existing fields | 0 | 167 | 833 | 2.4 ms | 22.6 ms |
| Import records available | 113 | 167 | 720 | 3.5 ms | 343.1 ms |

The [hosted engine run](https://github.com/praneshrajan15/dataforge/actions/runs/48949267140)
produced matching decision digests at 1, 26, 100 and 1,000. No scored unsafe
proposal or incorrect projected repair occurred. Timings include model
validation and solver work for DataForge. The ordinary procedure consumes
plain dictionaries. The additional origin arrays occupied 442,497 JSON
bytes over the 1,000 inputs. Standalone delivery cost remains unknown.

A separate [receiver exercise](../tests/fixtures/duplicate_import/scale.json)
issued two controlled batch downloads per size. Every pair was unedited.
Both decisions had to agree before the native mutation. Both clients had
to retain all earlier transactions and exactly one of each new purchase.

| Pairs | Import and sync | Prepare and decide | Apply, sync and read | Verified |
|---:|---:|---:|---:|---:|
| 1 | 0.389 s | 0.306 s | 0.139 s | 1 |
| 26 | 0.752 s | 0.495 s | 0.298 s | 26 |
| 100 | 1.577 s | 0.775 s | 0.640 s | 100 |
| 1,000 | 9.565 s | 4.427 s | 4.107 s | 1,000 |

The table shows one run per size. A [repeat](../tests/fixtures/duplicate_import/scale-repeat.json)
verified 1,000 pairs again in 25.13 seconds, including both downloads and all
checks. Driver peak memory reached 569,888 KiB in the first run. Total browser
memory and SQL counts are unmeasured. An [earlier overlapping batch](https://github.com/praneshrajan15/dataforge/actions/runs/48949117961/job/150551859578)
produced 51 rows instead of the expected 52 before any repair. The successful
stress run uses disjoint amounts between batches. The cause of that collision
remains unproven. Timing claims exclude the collision and recovery from it.

## Challenge the result

1. In a throwaway checkout, change the note in one receipt or swap a client
   event across runs. The grader must reject it. The [external digests](../tests/fixtures/duplicate_import/anchors.json)
   come from the individual hosted job logs. They detect inconsistent capture,
   without proving the honesty of the producer.
2. Replay the installed-checkout tests with
   `python -m pytest tests/integration/test_duplicate_import.py`.
   The offline grader in [readback.py](../scripts/ci/actual/readback.py) uses
   only the standard library. It reconstructs balances and classifications
   independently of the repair code.
3. To reproduce the live experiment use the public GitHub-hosted
   [Actual workflow](../.github/workflows/actual-recovery.yml) and
   [decision workflow](../.github/workflows/duplicate-import.yml).
   The latter exercises offline mobile and service-backed desktop views.

**Conclusion.** The recorded origins helped both implementations. The ordinary
procedure matched the decisions at lower execution cost. Keep the regression
and replay. There is no demonstrated standalone product advantage or measured
customer benefit.
