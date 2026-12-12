# When the right invoice total hides the wrong payment

A ₹100 sales invoice has two installments. A journal settles ₹90. An operator
pays the remaining ₹10 against the **second** installment. Cancel the journal
while keeping that payment submitted. What should the next operator see?

| Amounts due | Basic | Tax | Total |
|---|---:|---:|---:|
| Issued | ₹84.75 | ₹15.25 | ₹100.00 |
| Journal reconciled | ₹0.00 | ₹10.00 | ₹10.00 |
| Payment submitted | ₹0.00 | ₹0.00 | ₹0.00 |
| ERPNext after journal cancellation | ₹74.75 | ₹15.25 | ₹90.00 |
| Preserving the submitted reference | ₹84.75 | ₹5.25 | ₹90.00 |

**Both final schedules balance.** Each row also has positive principal, no
negative amount and paid plus due equal to principal. The discrepancy is
visible in the Payment Entry **Get Outstanding Invoices** result. It matters
if the submitted reference is authoritative for the installment that remains
settled. A policy that permits reallocating that receipt would need a different
rule.

The [upstream change](https://github.com/frappe/erpnext/pull/62671) describes
the limitation. Its [regression](https://github.com/frappe/erpnext/blob/0f7cd66afa9b13cc5ce9d47e5a5743527c335073/erpnext/accounts/doctype/payment_reconciliation/test_payment_reconciliation.py#L879-L899)
checks row validity and the total at the intermediate point. This experiment
also checks the surviving reference, selector and recovery. It reproduced the
same split for a purchase invoice. The frequency in live installations is unknown.

## Try it from this checkout

Use the installed candidate, or install the checkout in a fresh Python 3.12
environment with `python -m pip install .`. The command reads a single file.
It never connects to ERPNext.

```sh
dataforge inspect-payment-schedule playground/api/samples/payment_schedule.json
```

The [example](../playground/api/samples/payment_schedule.json) is a closed
snapshot for one company, invoice and currency. All amounts are integer paise.
Change the payment's **term** in a copy and repeat.

| Payment term | Result | What to look for |
|---|---|---|
| `"Tax Receivable"` | `repair` | Two proposed balance edits. New amounts due are 8475 and 525. |
| `null` | `held` | Two extremes among 1,001 admissible splits and the reference to investigate. No edits. |
| `"Basic Amount Receivable"` | `confirmed` | The stored split already respects this reference. |
| Original term but ledger due 8999 | `held` | A contradictory ledger cannot authorize an edit. |

Exit status 0 means a supported projection or a match. Status 1 means a hold,
including invalid input. A snapshot digest identifies the exact normalized
input. It authenticates neither the operator nor the source.

The same-origin Playground image serves `/playground/financial-repair`. Select
**Cancel ₹90 settlement**, **Run DataForge**, then **Preview repair** and
**Restore original**. Try **Remove term**. Each visit reconstructs the fixed
example from scratch. The server rechecks the in-memory preview and reverses
the edits. `GET /api/payment-schedule?evidence=missing` returns the decision as
JSON. The other choices are `second` and `first`. The recorded site test is
separate from these live calculations.

## What justifies a correction

The caller must supply every surviving payment on the invoice, a stable
identity per payment reference and installment, the invoice balance, the
independently observed ledger balance and the original installment amounts.
Use only submitted INR sales or purchase invoices without discounts, returns,
foreign exchange or other settlement types remaining. A missing term is
allowed when the amount and reference are known. An unassigned payment can be
split over installments in whole paise. Do not use this model where references
are indivisible, obligations share names or another contract changes priority.

For installment *i*, subtract its explicitly assigned receipts from its
principal to get residual capacity *cᵢ*. Remaining due *xᵢ* must satisfy

```text
0 ≤ xᵢ ≤ cᵢ
sum(xᵢ) = ledger due = invoice due = gross − sum(surviving receipts)
```

The [engine](../dataforge/payment_schedule.py) spends the unassigned amount
in forward and reverse order. Each prefix receives its largest feasible
allocation in one pass and its smallest in the other. If these bounds agree
for every prefix, consecutive differences fix every term. Otherwise the two
vectors witness ambiguity. Fully paid invoices illustrate why missing
attribution sometimes still permits a unique balance.

Proposals pass the shared safety filter. A separate integer model in Z3
checks feasibility, then asks whether **any** different balance vector is
possible. Only an unsatisfiable second query permits the proposed vector.
A solver failure holds the case. This checks one specification two ways.
It cannot discover an omitted business rule. The direct passes take linear
time in terms plus references, excluding sorting for the digest. The solver
builds independent term sums by scanning the references per term.

The [plain Python comparator](../scripts/ci/payment_schedule_native.py) uses
the interval from `max(0, debt − sum(other capacities))` to
`min(debt, own capacity)` for each term. A separate test enumerates every
assignment of a few paise across three terms. The comparator needs no solver.

## Recheck the observations

Run from the repository root. The first check needs only the standard library.

```sh
python scripts/ci/payment_schedule_readback.py tests/fixtures/payment_schedule/erpnext
python -m pytest -o addopts="" -q tests/integration/test_payment_schedule.py
```

[ERPNext records](../tests/fixtures/payment_schedule/erpnext/) include both
procedures, environment revisions, selector outputs and before/after journal
images. The reader recomputes the chain and matches the submitted payment,
both documents, the persisted terms, the operator's selector, the opposing
cancellation order, an intervening one-paisa edit and the independent request.
The hashes detect inconsistent records. Someone who can replace every file
can also recompute the chain. Compare the pinned hosted run or rerun on a
fresh site if provenance is in doubt.

The captured site should return the following result.

```json
{
  "selector_verified": true,
  "recovery_verified": true,
  "request_matches": false,
  "release": false,
  "run": "48941691812"
}
```

**A green regression leaves release blocked.** A separate ₹1,000 invoice has
two ₹500 terms. After a ₹400 journal receipt, ERPNext computes ₹500 for a
draft request on the first term, which has ₹100 left. No request was submitted
or sent. This is the [separate upstream report](https://github.com/frappe/erpnext/issues/65779).
The test evaluates a payment-request amount and has no authority to issue,
cancel or approve a real request.

**12 December follow-up.** The original reader could incorrectly credit a successful
control from another run. Archived observations remain readable but cannot clear
release. New observations bind the run, attempt, application instance, source
revisions, case and captured state. A matching control additionally needs a
correct draft on the actual repaired invoice and term before rollback.
The [same-invoice experiment](https://github.com/praneshrajan15/dataforge/actions/runs/48948118791)
found that ERPNext refuses this draft because a Payment Entry already exists.
The separate control still returned ₹500. Replay both outcomes with
`python scripts/ci/payment_schedule_readback.py tests/fixtures/payment_schedule/bound`.
The JSON result includes `target_blocked: existing_payment_entry` and `release: false`.

### Database boundary

The [fixture adapter](../scripts/ci/erpnext_schedule_adapter.py) runs only on
a disposable GitHub-hosted test site with outbound mail muted. The two-term
test is intentionally stricter than the general snapshot model. Both
procedures share the locking, journal, storage and verification code. The
ordinary procedure computes its own credit vector. The DataForge procedure
uses the same inspector as the CLI and Playground.

1. Lock the submitted invoice, journal, payment, child records and matching
   payment ledger entries. Reconstruct the snapshot and compare it to the
   approved image, even if the parent modification time stayed unchanged.
2. Require a supported repair and recheck it against the submitted reference
   at the write boundary. A fault injection supplies ₹80 and ₹10. This also
   totals ₹90 and must be refused before writing.
3. Within one MariaDB transaction, record both images and the prior hash.
   Change only `paid_amount`, `outstanding` and their INR base equivalents on
   the two rows. Check the result before commit. Read again in a fresh
   transaction and query the Payment Entry workflow.
4. Retry writes zero rows. Restore only over the exact projected post-image.
   A later one-paisa edit blocks rollback until the simulated editor reverses
   it. Interrupting either apply or rollback after row one must roll back
   that transaction, including its journal insertion.

The probe separately checks hashes of invoices, payments, journal records,
references, general and payment ledger entries, other schedules and the
untouched fields of the target rows. Recovery here restores the observed
logical records with an appended audit history. This does not establish
physical database byte equality, crash durability across server loss or
isolation against every possible concurrent writer. The edits are
interleaved commits. Neither public surface offers an ERP writer.

## Matched comparison on 12 December 2026

The [generated cases](../scripts/ci/payment_schedule_trials.py) choose the
obligations before injecting a defect. Parameters, order and document types
vary within eight published families. The run chooses a fresh seed and
checks equal input hashes. Larger draws contain the smaller prefixes. These
synthetic variations do not measure generalization to unseen customer incidents.

| Invoices | Python ms | DataForge ms | Python peak KiB | DataForge peak KiB | Repairs / confirmed / held per procedure |
|---:|---:|---:|---:|---:|---:|
| 1 | 0.091 | 14.02 | 47,696 | 86,448 | 1 / 0 / 0 |
| 10 | 0.170 | 19.84 | 47,824 | 86,720 | 3 / 2 / 5 |
| 100 | 1.206 | 109.30 | 47,952 | 86,976 | 25 / 13 / 62 |
| 1,000 | 11.162 | 1,091.97 | 51,024 | 96,960 | 250 / 125 / 625 |

[Timing receipts](../tests/fixtures/payment_schedule/comparison/) from
[run 48940854590](https://github.com/praneshrajan15/dataforge/actions/runs/48940854590)
at `7f43af7`. Each process used the same strict validation and imported both
implementations. Runtime excludes imports and generation. Peak RSS is the
process high-water mark. Both procedures made zero database queries. All
registered dispositions, balance projections and reason codes matched.
No human judged explanation quality. These measurements cover one run,
including decision checks, with no claim about production throughput.

The [site run](https://github.com/praneshrajan15/dataforge/actions/runs/48941691812)
uses actual ERPNext documents. It counts calls to the Frappe SQL method
during successful apply. Timings include launching the DataForge CLI in a
separate Python environment. The comparator runs inside Frappe. Each number
is a single observation. Setup and the subsequent independent selector check
are outside this timer. The hosted job spent 15 seconds creating and installing
the isolated DataForge environment, 17 seconds installing Frappe prerequisites
and 318 seconds provisioning and testing the shared site. These timings give
the reproduction cost on that runner. They tell us little about the work of
an implementation partner.

| Operator workflow | Python ms | DataForge ms | SQL calls per procedure |
|---|---:|---:|---:|
| Sales | 15.83 | 289.02 | 56 |
| Purchase | 14.60 | 284.51 | 50 |

The ordinary program matched the decisions and cost less machine time.
There is no measured DataForge advantage here. Shared execution also prevents
a claim of better recovery. The time to establish complete evidence, operator
effort, live incidence, and a fresh model-assisted comparison remain unknown.
No paid model was used.

### Could ERPNext prevent the problem?

The [prevention comparison](https://github.com/praneshrajan15/dataforge/actions/runs/48942647558)
used three independent sites. Each ran a sales cancellation and a separate
journal receipt against a ₹1,000 invoice. No repair ran in these sites. The
[preserved outputs](../tests/fixtures/payment_schedule/prevention/) include the
ERPNext, Frappe and Payments revisions. The older applications needed
compatible framework fixtures, so these are whole-stack observations. They
do not isolate one patch's causal effect.

| Pinned revision | Selector after cancellation | Separate first installment after ₹400 receipt | Unsent request |
|---|---|---:|---:|
| [Baseline 0f7cd66](https://github.com/frappe/erpnext/commit/0f7cd66afa9b13cc5ce9d47e5a5743527c335073) | ₹74.75 / ₹15.25 | ₹100 | ₹500 |
| [Closed journal proposal 57973](https://github.com/frappe/erpnext/pull/57973) | ₹84.75 / ₹5.25 | ₹500 | Stopped before draft |
| [Payment-request proposal 70342](https://github.com/frappe/erpnext/pull/70342) | ₹74.75 / ₹15.25 | ₹100 | ₹100 |

The [journal proposal's job](https://github.com/praneshrajan15/dataforge/actions/runs/48942647558/job/150531038000)
**failed** the assertion on the two stored installments. The first case had
already recorded the correct allocation. In the second, the actual pair was
₹500 / ₹500 instead of ₹100 / ₹500. The failed precondition remains in the
test. No request amount can be inferred from that run. The two proposals
are separate historical heads. Neither is evidence of an installed fix or
a repair of earlier records.

## Run the site tests

Use a public GitHub-hosted Ubuntu runner with Actions enabled. The workflows
reject a local site. Their push filters include the experimental branch
`codex/payment-schedule`. Where the workflows are installed on the default
branch, they also support manual dispatch.

- [Native case and repair](../.github/workflows/payment-schedule.yml) provisions
  MariaDB, pins Frappe, ERPNext and Payments, exercises the focal sequence and
  checks the saved observations outside Frappe.
- [Alternatives](../.github/workflows/payment-prevention.yml) provisions an
  independent site per revision and observes the same operations without a repair.
- [Synthetic comparison](../.github/workflows/financial-repair.yml) runs the
  decision and replay tests plus web checks. To replay the timing draw on
  a hosted Linux runner, run `python -m scripts.ci.payment_schedule_trials native 56b1cee9b88c2cdb4c3165a06e41c1c1 native.json`
  and repeat with `dataforge` and a different output filename.
- [Container checks](../.github/workflows/playground-container.yml) exercise
  desktop and mobile Chromium, narrow reflow, accessibility, evidence changes,
  rollback and refusal of invalid requests. Use a feature branch for tests.
  The main branch can publish an image.
  The experimental branch also captures seven HTML states and three JSON
  decisions as a self-contained `financial-replay` artifact. Open `index.html`
  after extraction. It is a recording of the test image. The optional source
  links require network access.

**Challenge the result.** Copy the `erpnext` fixture directory. In the copy
of `sales.json`, change only `arms.dataforge.applied.selector` back to
`before.selector`. Running the reader on that directory must now fail with
`operator readback`, even though the saved database rows are still correct.
The [replay tests](../tests/integration/test_payment_schedule.py) also check
a broken journal, an incomplete rollback, a lost edit and a false release.
