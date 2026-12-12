# One purchase on two devices

**12 December 2026 · Reproducible application experiment**

A budget starts with $100. Two clients independently download one $30 purchase.
The first copy is split between Food ($20) and General ($10). The other carries
the note “Weekend shop”. After sync the budget shows $40.

In [five hosted browser jobs](https://github.com/praneshrajan15/dataforge/actions/runs/48949444755),
the proposed upstream correction restored $70 while discarding one of the edits.
The choice depended on the generated transaction IDs. A reviewer selecting the
pair for native Merge could preserve both. Two automated procedures with the
same additional evidence could also preserve both.

## Try it

Open [the replay](../playground/web/public/recovery/index.html) in a browser from
this checkout. It works offline. Choose a different surviving ID, remove the
import records, or give the two copies conflicting notes. The order of two
independent edits carries no authority. The example illustrates this by changing
the timeline while keeping the same decision input.

The engineering view downloads one CLI input and a bundle of synthetic receipts.
With this checkout installed, run the following on a downloaded example.

```sh
dataforge inspect-duplicate-import snapshot.json
```

Exit 0 means `keep` or `repair`. Exit 1 means `hold`, including malformed input.
All amounts are integer USD cents. This command has no write capability.
The Playground service offers `GET /api/duplicate-import` with fixed scenario
and ordering choices. The page labels live evaluations and recorded examples.
There is no connection to an external budget.

## What was observed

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
