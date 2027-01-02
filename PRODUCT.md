# DataForge — Product Constitution

This is the canonical statement of what DataForge is, why it exists, and the
principles it must never violate. When any other document (README, ARCHITECTURE,
DECISIONS, docs/) conflicts with this file on purpose, philosophy, or principle,
**this file wins** and the other should be corrected to defer to it. Keep other
docs short and pointed here rather than restating the thesis.

This file states purpose and principle. It does not restate measured numbers,
release status, or command surfaces — those live in `README.md`,
`BENCHMARK_REPORT.md`, `docs/evidence/`, and the generated benchmark blocks,
which are the authoritative sources for anything with a number in it.

---

<a id="1-the-thesis-one-sentence"></a>

## 1. The product thesis

**DataForge's sole mission is to advance the frontier of autonomous tabular data
repair.** The ambition is a system an operator can entrust with a recurring
repair from discovery through verified recovery. It must know which value the
evidence supports, which actions the owner has authorized, and when to ask for
help. The receiver must be able to check the resulting data and recover from an
incorrect change.

The owner calls this ambition *highest frontier transcendence*. Reaching it
means demonstrating that operators can safely delegate repairs beyond what
the strongest available alternatives deliver. This direction took effect on
10 December 2026. The verifiable mutation protocol is one means of earning
that trust. The dated findings below explain why write authority is narrow.
For what a particular release can do, start with its
[installation guidance and evidence](README.md).

### Product decisions

Set the evidence requirement by the consequence of being wrong. Maintenance
within an existing contract needs a focused regression and the applicable
integration checks. A new writer, permission or recovery path needs independent
readback of the authorized effect, preserved work and recovery under interruption.
Identify the responsible operator before granting authority.

Use the following process for a new market, delegated outcome, increase in
authority or comparative claim. Experimental results stay experimental.
Commercial expansion remains on hold until independent evidence shows an
incremental benefit against a maintained alternative after maintenance costs.
A tie, loss or incomplete verification leaves that decision unchanged.

1. **Identify the job and the buyer.** Pick one market and one recurring failure
   for the decision. Name the operator, the person who bears the cost of a wrong
   repair, the budget owner and the downstream workflow where success is visible.
   Ask what that buyer would still pay DataForge to do if OpenAI or Anthropic
   offered the proposed feature for free tomorrow.
2. **Investigate the strongest alternatives available to that operator.**
   Check dated primary sources for current platform capabilities, the native or
   manual workflow and relevant repair research. Identify what advantage might
   endure, such as correction outcomes collected with permission, integration at
   the point of repair, responsibility for recovery, or domain knowledge that
   resolves an otherwise ambiguous value. Say who grants any necessary data
   rights and what observation would disprove the advantage.
3. **Verify the difference on the real task.** Set acceptance and stop criteria
   before comparing approaches. Give them the same inputs, business rules,
   permissions, labels and resource budget. Use held-out errors, already-correct
   records and ambiguous cases. Read back the persisted data through the
   receiver's normal workflow. Count correct repairs, collateral changes and
   abstentions separately. Check the downstream result and exercise recovery.
4. **Base the decision on what was observed.** Record the comparison, versions,
   limits and the outcome that would reopen the choice. Technical results can
   support a capability claim. A claim about demand needs evidence from the
   buyer, such as a paid pilot or renewal tied to that outcome. When evidence
   is missing, record what would resolve the uncertainty. Defer the commitment,
   wider write authority or market claim until its criteria are met.

<a id="11-why-the-sentence-changed-2026-08-13"></a>

### 1.1–1.5 Historical thesis record (moved to `docs/trust/thesis-history-2026.md`)

The dated investigations and retractions from 2026-08-13 through 2026-09-16 (originally
sections 1.1–1.5, including the out-of-order `1.5` and duplicate `1.4` headings) are
preserved **verbatim** in
[docs/trust/thesis-history-2026.md](docs/trust/thesis-history-2026.md). Nothing was
deleted or sanitized; see section 5 for why retracted claims remain on the record.

Summary of what remains binding from that record:

- **Attestation normative checks:** A third party can check integrity and coherence
  across **13** normative checks in `dataforge.attestation.NORMATIVE_CHECKS`
  (including `authority_is_entailed`, added after the 2026-09-16 text that read
  *twelve*). Deep solver re-verification remains Python-only.
  [`specs/SPEC_repair_attestation.md`](specs/SPEC_repair_attestation.md) ·
  `scripts/ci/spec_correspondence.py`.
- **No discriminating premise, no unsupervised write:** Write authority follows
  constraint provenance (declared, not mined) and enforceable constraint kinds.
- **Consumer and population rules:** Name the consumer before hardening a component;
  derive every gate's policed population instead of restating it; measure the path
  that writes unconditionally.

---

---

## 2. Purpose

An operator should be able to delegate a recurring repair and still account
for every change to the source of truth. A plausible correction to the wrong
record can pass a schema check and corrupt the report someone acts on. DataForge
exists to carry a repair through to the right record and value, or hand the
operator the unresolved question and the evidence needed to decide.

---

## 3. Philosophy

- **Autonomy must be earned for each workflow.** Measure how many errors reach
  a correct resolution, which valid values are disturbed, and how the operator
  can verify and undo a write. A check establishes only what its premise covers.
  A receipt or certificate that labels a write `proven` means that write is
  checkable against the stated premise. It is not a claim that the value is true
  in the world.
- **Abstention is a first-class, high-integrity output.** When the correct value
  is not derivable from the data and not provable, refusing to guess — and saying
  why — is the correct behavior, not a failure.
- **Detection and correction are different problems.** Flagging that a value is
  wrong is often easy; producing the exact right value is frequently impossible
  without external knowledge. DataForge measures and reports them separately and
  never lets a high detection rate imply a correction it cannot make.
- **The floor is deterministic; everything else is additive and gated.** The
  proven deterministic path is the guaranteed baseline. New detectors, LLM
  corrections, and the agent loop may only add on top of it and may never regress
  it.

---

## 4. First principles

1. Identify the intended record, edition, unit and source of truth. A value
   can satisfy every declared rule and still be wrong for that record.
2. Distinguish the right to inspect, propose, change, publish and recover.
   A convincing explanation, a model score or a tool flag grants none of them.
3. Before acting, establish the recovery procedure and what would make it
   unsafe. Preserve later independent changes and earlier published editions.
4. When several answers fit the same observations, seek evidence that
   distinguishes them. Hold affected outcomes while reasoning about which
   authorized work is independent. Explain the smallest unresolved decision.
5. Fail closed on missing proof or disagreement. Challenge the proposed
   repair with an independent implementation or reader and a plausible wrong
   answer. Test recovery through the same downstream workflow.
6. Keep benchmarks reproducible. Retain exact inputs, versions, scoring and
   outputs. State assumptions and uncertainty for statistical claims. Reserve
   distribution-free guarantees for methods that establish them.

---

## 5. The honesty doctrine (non-negotiable)

These rules bind all public artifacts — code comments, docs, benchmark reports,
model cards, and release evidence:

- **Report detection and correction separately, per error class.** Never publish
  only an aggregate that hides where the tool is weak.
- **Qualify every claim precisely.** State exactly what a number measures and
  against what baseline, **and whether two numbers are protocol-comparable.**
  DataForge's hospital correction result (0.8352) is measured by its own harness;
  the Raha+Baran baseline (0.73, transcribed from BClean Table 4) is measured under
  BClean's protocol. They are **not a protocol-controlled head-to-head**, so the
  honest phrasing is "competitive with / in the range of the Raha+Baran baseline
  under our scoring," never an unqualified "beats," and never "absolute
  state-of-the-art" (other systems report higher elsewhere). Precision in claims is
  itself part of the product.
- **When you cannot certify, say so with a reason, not a magic number.** A
  disabled auto-apply threshold is recorded with its cause (e.g.
  `uncertified_classes`), never presented as a model judgment.
- **Never pre-claim an external event.** Publication, live surfaces,
  design-partner validation, and model-quality milestones ship their evidence
  *after* the event, never before.
- **Never rewrite frozen historical evidence.** Past run snapshots, training
  curricula, and released tokenizer vocab are factual records of what happened and
  must not be edited to look better.

---

## 6. Vision

The long-term vision is frontier autonomous data repair in the workflow where
people rely on the data. An operator can delegate a class of recurring errors,
specify the authority for each correction, inspect exceptions and independently
confirm that the repaired data reached its consumer. Each expansion of autonomy
must earn the same trust in its own domain.

---

## 7. Mission

Pursue that single mission one repair workflow at a time. Use the local-first,
provider-agnostic engine to test what can be delegated safely, retain a path
for human judgment and recovery, and publish reproducible evidence for each
capability claimed. The same [product decision standard](#product-decisions)
governs features, integrations and increases in write authority.

---

## 8. The safety invariant (must hold on every surface)

Each writer must bind the permitted target, proposed change, current state,
decision authority and recovery method. Before extending a writer, trace the
actual entry point to its mutation and back to the intended reader. A client
must never silently substitute a different path to get a write through.

### Engine proposals

Keep the safety filter, applicable verification, eligibility check and
journaled application in the shared engine. Confirming an escalation does
not make a proposal correct. Keep the default hold for unproven agent values.
Describe any explicit override and its limits in the result.

- With a declared schema and independent agreement enabled, the SMT and
  Direct verifiers must agree on applicable constraints. Check coverage of
  the target column and evidence for the value separately. A mined pattern
  can inform review without authorizing a write.
- Without a schema a deterministic proposal can receive only a structural
  check. Detector eligibility limits that path. Inferred guards on untrusted
  proposals are advisory. Neither is a guarantee of value accuracy.
- Independent proposals can yield a subset. Reconcile that subset with
  the actual writes, protected records and withheld changes. Never imply
  an entire batch succeeded just because a transaction was committed.

### Exact approvals and recovery

The [approved batch commands](README.md#approve-an-exact-batch-in-011)
use a distinct operator decision and recovery record. They require the
selected edits together. An approved replacement conveys what the operator
selected. Its business correctness still depends on independent evidence.
Keep the approval state private. Treat unresolved writes as uncertain until
reconciled. Changes to the rules themselves need their own authority.

A journaled CSV restore needs the journal, original snapshot and matching
current post-state. A DuckDB restore concerns the relation. Exact approvals
use their own undo path. Recovery of a source alone cannot establish the
state of a published copy or a dependent job.

An [attestation](specs/SPEC_repair_attestation.md) can travel independently
of the journal. Check what was actually issued, which digest was compared,
whether a signature was verified and which checks were skipped. Verification
does not reproduce a solver run, determine business truth or supply recovery
bytes. See [writer coverage](docs/trust/write-surface-uniformity.md) and
[rule changes](docs/trust/authority-is-mutable.md) for prior investigations.

---

## 9. Where DataForge fits (honest positioning)

- **An operator's existing data tests** can identify records that violate a
  declared rule. Compare DataForge with the whole workflow that follows a
  failure, including any SQL correction and downstream check the operator
  already runs. [dbt data tests](https://docs.getdbt.com/docs/build/data-tests)
- **Statistical/Bayesian correctors (HoloClean, Raha+Baran, BClean)** achieve
  strong correction F1 but offer no per-fix formal proof, no reversibility
  guarantee, and no distribution-free auto-apply certificate. **Stronger than this file
  used to imply:** the very table this project transcribes its Raha+Baran baseline from
  reports its own system, and one other, *above* DataForge on hospital. So the correct
  summary is that these systems win on accuracy and DataForge does not compete there.
  Figures and provenance: the citation-only table in `BENCHMARK_REPORT.md`, which this file
  deliberately does not restate (see the note at the top on where numbers live).
  **Why none of it is head-to-head, and the one axis that actually differs:**
  [docs/trust/baseline-protocol-comparability.md](docs/trust/baseline-protocol-comparability.md).
  Their premises were supplied by a user or an oracle; ours was mined from the dirty table.
  That is a harder problem and it is where our measured failures live -- so the honest
  reading is not "we are behind", it is that the numbers answer different questions.
- **LLM-based cleaners are now ahead of us too, and one of them partially corroborates
  abstention.** Cocoon (arXiv:2410.15547) outscores DataForge on hospital: **F1 0.90**
  against Raha+Baran's 0.72 and HoloClean's 0.63 in its own Table 1.

  **Corrected 2026-09-12, because this bullet overstated the corroboration in the
  direction that flattered us.** It previously said "On flights it abstains, arguing the
  benchmark's arrival-time dependency is ambiguous and that preserving the uncertainty is
  preferable -- the same conclusion this project reached about the same dependency,"
  and called that "better evidence for the abstention thesis than any score of ours."
  Cocoon does **not** abstain on flights. It reports **F1 0.57 at precision 0.91 and
  recall 0.42**, and it **loses** to Raha+Baran's 0.70. What its authors describe is a
  "more semantically cautious approach to ambiguous corrections" -- reduced *recall* from
  caution, which is a weaker and different thing than declining to answer. They do
  attribute the gap to ambiguity in the benchmark's flight-number/arrival-time dependency,
  which is the same dependency this project singled out, so the convergence is real; it is
  convergence on *where the ambiguity lies*, not on abstention as the response to it.
  Cocoon also beats DataForge on flights (0.57 against our 0.4467 with
  `allow_entity_consensus`, 0.0000 deterministic), which the previous wording left out.
  None of it is protocol-comparable. Verified against the paper, not restated from this
  repository.

- **Conformal / guaranteed automatic repair is prior art, and must be cited as such.**
  Jäger & Biessmann, *From Data Imputation to Data Cleaning* (AISTATS 2024, PMLR v238),
  proposes Conformal Data Cleaning: cell-level automatic identification *and fixing* of
  tabular errors with distribution-free guarantees from conformal prediction. "Automatic
  repair with a statistical guarantee" is therefore occupied ground, and any novelty claim
  here has to name the distinction rather than assume it. The distinction is real: theirs
  is a coverage guarantee over a predictive interval, ours is an SMT-discharged proof that
  a written value satisfies stated constraints, plus reversibility. Those are different
  claims with different failure modes -- a conformal guarantee degrades silently under
  distribution shift, a constraint proof is only as strong as the constraints -- but they
  are not unrelated, and this file implied a gap in the literature that does not exist.
- **LLM "clean my data" tools** are fluent but miscalibrated and unverifiable.
  DataForge does not assert this — it *measured* it, and its LLM corrector
  therefore stays propose-not-apply until measurement earns otherwise.
- **Observability platforms now do gated remediation.** Monte Carlo shipped a Remediation
  Agent (2026-08) that emits a root cause, a confidence level, explicit abstention when
  evidence is thin, and one action from a closed set -- then delegates execution rather
  than performing it. So "nobody attempts automated repair, everyone stops at detection" is
  no longer true and must not be used as positioning. Current alternatives also
  document automated responses and checks on candidate repairs. Evaluate the
  evidence each accepts and the state it delivers before claiming a difference.
  [Snowflake violation actions](https://docs.snowflake.com/en/user-guide/data-quality-actions)
  · [DataRanger](https://github.com/akshaysharma1088/dataranger)

The value to test is whether an operator can delegate more correct repairs at
an acceptable risk and cost, with an outcome the receiver can verify.

**One qualification on "reversible", because the storage layer already provides it.**
Apache Iceberg and Delta Lake give snapshot-based rollback and time travel as a table
primitive, across Spark, Trino, Snowflake, BigQuery, DuckDB and more. Byte-level undo is a
commodity on any table in a lakehouse. What is *not* a commodity is a receipt stating what
was changed, on what premise, verified how, and reversible to which recorded hash -- so the
differentiator is **justified** reversibility, not reversibility. Leading with the latter
invites the correct answer "Iceberg does that."

---

## 10. When DataForge is the wrong tool

Do not use DataForge for streaming data, very large warehouse tables under strict
low-latency SLAs, regulated workflows that require every fix to be human-authored,
or teams already well served by maintained assertion suites. It is currently best
suited to local tabular profiling, provable repair, benchmark research, and
training/evaluation work. Choosing the honest scope is part of the doctrine.

**And one thing it is no longer for at all.** The supervised/RL training subsystem was
excised on 2026-09-07 and now lives, frozen, in [archive/training/](archive/README.md). It
never passed its own gate and never contributed a write: best recorded `sft_f1` 0.0202, with
the v7 candidate proposing nothing on 576 opportunities. This is section 1.3's rule applied to
this repository rather than restated by it -- an audit found that "name the consumer before
hardening" had been satisfied by *disclosure* rather than *reallocation*, with the subsystem
documented as unconsumed and then maintained anyway. The excision deleted **no tests and no
coverage**: every test still runs against the archived package, because three of them are
parity tests over `dataforge/repair_contract.py` and `dataforge/release/model_family.py`, and
removing them would have destroyed product coverage under cover of a cleanup.
`tests/unit/test_archive_excision.py` fails if any product module imports the archive.

---

## 11. Authority and pointers

- Measured numbers, commands, and release status: [README.md](README.md),
  [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md), `docs/evidence/`.
- System design and the safety invariant in depth:
  [ARCHITECTURE.md](ARCHITECTURE.md).
- Trust properties: the accuracy frontier ([docs/trust/accuracy-frontier.md](docs/trust/accuracy-frontier.md)),
  the inferred-guard gap registry ([docs/trust/inferred-guard-gaps.md](docs/trust/inferred-guard-gaps.md)),
  and constraint circularity ([docs/trust/constraint-circularity.md](docs/trust/constraint-circularity.md)).
- External positioning and why no cited number is head-to-head:
  [docs/trust/baseline-protocol-comparability.md](docs/trust/baseline-protocol-comparability.md).
- Decision history and rationale: [DECISIONS.md](DECISIONS.md).
- Current direction and decision requirements: [Product decisions](#product-decisions).
  Earlier verification-first positioning: [docs/STRATEGY.md](docs/STRATEGY.md).
- Engineering conventions and evidence boundaries: [CLAUDE.md](CLAUDE.md).
- Hosting policy and recovery in the existing Azure subscription:
  [Azure deployment runbook](playground/web/DEPLOY.md).
- Historical release criteria remain available in `dataforge release full-vision`,
  [the gate description](docs/docs/full-vision.md) and the [earlier roadmap](docs/ROADMAP_FULL_VISION.md).
  Check current product decisions before treating any item as planned work.

License: Apache-2.0.

---

## 12. Flagship focus and pre-registered frontier gate (2026-12-31)

To concentrate effort without discarding existing qualified infrastructure,
**Invoice & Recurring Financial Reconciliation** (`invoice_reconciliation`,
`invoice_evidence_v2`, `invoice_proof`, `invoice_report`, and typed
`guarded_repair_rule_v1` templates) is designated the flagship expansion track.
Expansion of `surfaces`, `adapters`, `checkpoint`, and standalone dispatch
experiments in [docs/operator/support.json](docs/operator/support.json) is
frozen until the flagship clears the pre-registered benchmark gate below. No
existing qualified command or frozen historical evidence is removed.

### Pre-registered Go/No-Go criteria

- **Safety (hard):** zero wrong auto-writes on protected values, legitimate
  outliers, unit/basis mismatches, cancelling-total traps, and stale or
  conflicting evidence across unseen held-out seeds.
- **Receiver verification (hard):** 100% independent replay pass rate via
  `invoice_evidence_proof_v2` without private journal access, verified physical
  readback, and safe hold/quarantine under interruption or outside edits.
- **Native baseline comparison:** on unseen multi-source, partial-evidence, and
  recurring-close workloads in GitHub Actions, `dataforge_v2` must strictly beat
  a matched native SQLite script on at least one of: resolved true repairs at
  zero wrong auto-writes, queries/escalations saved across recurring closes via
  revocable rules/routes, or verified recovery under interruption/outside edits.
  Maintenance line count must be reported alongside results.
- **Free tool-using LLM comparison:** lower wrong auto-write rate (0 vs.
  non-zero) and strictly lower recurring per-batch cost once guarded rules
  compile, without relying on uncalibrated LLM confidence.
- **Demand boundary:** clearing these technical gates supports a capability
  claim only. Any market or commercial claim requires at least one external
  operator completing at least two consecutive recurring closes.

