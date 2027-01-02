# Review 1 record: is DataForge’s picture of its world true?

**Revision read:** `9626fb64a8c37323fac3fccc390d59d5933b46b4` (`main`, 31 Dec 2026 21:32 IST).

**Review:** 1 of 3 (read). Reviews 2 (break) and 3 (live with) are not started.

**Status:** Review 1 is begun, not finished. This file records the map, coverage, findings, and open questions from that read. It does not change product behavior, tests, living docs, or frozen historical evidence.

**Inferred intent:** keep the safety invariant, honesty doctrine, frozen evidence, and qualified write/recovery paths; judge whether the product’s picture of tabular repair is true; treat invoice close as the declared flagship expansion; do not widen write authority.

---

## How this piece of the world works

A table is a snapshot of records about things in the world. A cell is a recorded value for a field of a named record, at an edition, in a unit.

What exists: records, fields, editions, constraints, evidence from a named issuer, proposals, writes, journals, published copies, receivers.

What can happen: a value is entered wrong, missing, duplicated, reversed after close, or correct but unusual. Evidence arrives late or conflicts. A later independent edit lands. An interrupted write leaves the outcome unknown.

What must always hold:

- Truth is correspondence with the world or with an authorized source, not mere consistency with rules.
- Detection (something is wrong) and correction (the right value) are different.
- Authority to write is granted by an owner. A detector, a model, a mined pattern, or a passing validator grants none.
- A write binds target, change, current state, authority, and recovery.
- Recovery restores the prior edition and refuses to destroy a later independent change.
- A receiver must be able to check the delivered data without the writer’s private journal.

Who may decide: the data owner declares rules and evidence; the operator applies, approves, and recovers; the system may propose, hold, or refuse; the receiver verifies.

Awkward cases the code must still be able to tell: a value that satisfies every rule but is wrong for that record; two rows that are the same entity; a credit or reversal after close; a customer who is also a supplier; last year’s value still tellable; identifiers with leading zeros; a later independent edit; totals that cancel while rows are wrong.

The field’s names for this work: integrity constraints, functional dependencies, denial constraints, repairs, consistent query answering, entity resolution. Leading designs: Ilyas & Chu’s cleaning taxonomy; Holistic / NADEEF constraint repair; HoloClean / BClean probabilistic repair; Raha+Baran detect-then-correct; Cocoon LLM cleaning; conformal cleaning. What they make easy is accuracy or consistency. What they leave unfinished is justified, recoverable, receiver-checkable writes. Before software, Pacioli’s books already required: never erase a wrong entry, post a contra with a reason, keep an unbroken trail, and have a second person read the result back.

---

## The map

```mermaid
flowchart TB
  subgraph world [World]
    Record[Named record at an edition]
    Evidence[Authorized source]
    Owner[Owner grants write]
    Receiver[Independent reader]
  end

  subgraph core [Qualified CSV repair]
    Detect[Detectors]
    Propose[Repairers]
    Safety[SafetyFilter]
    Verify[SMT plus Direct fail-closed]
    Journal[Hash-chained journal plus snapshot]
    Mutate[CSV mutation]
  end

  subgraph otherWrites [Other write regimes]
    Batch[Approved batch]
    Invoice[Invoice reconciliation]
    EvidenceWrite[Dispatch evidence]
    ReportWrite[Report publication]
    Duck[DuckDB repair deferred]
  end

  Record --> Detect
  Evidence --> Invoice
  Owner --> Safety
  Detect --> Propose --> Safety --> Verify --> Journal --> Mutate
  Invoice --> Batch
  EvidenceWrite --> Batch
  ReportWrite --> Verify
  Mutate --> Receiver
  Batch --> Receiver
```

**Code’s version, beside the world’s:**

- Core repair treats a CSV as a bag of cells addressed by row index. Identity is position unless an external fix supplies a `where` key.
- Authority is a declared schema whose constraint kinds a verifier can reject. Mined constraints may tighten checks; they do not grant writes.
- `proven` means trusted provenance or a covering schema, not correspondence with the world.
- Invoice close is a different picture: business key `(invoice_id, currency, revision)`, issuer edition, amount-only writes, journal-free replay.
- Recovery is four regimes: CSV repair journal, approved CSV batch, DuckDB repair, approved DuckDB batch. Reports add a fifth publication machine.

Hidden links: schema YAML is read twice (lenient CLI loader vs strict premise); invoice and evidence writes join `approved_batch` through `source_authorization`; receipts, attestations, and the browser share `dataforge/domain/vocabulary.py`; apply hashes post-serialization bytes, revert restores snapshot bytes.

---

## What was read, what was not, what was assumed

**Covered in full:** product constitution, ADRs, support matrix, domain vocabulary and premise, table model, schema, repair engine, safety, verifiers, transactions, approved batch, detectors, repairers, invoice v1/v2 and guarded rules, CLI registry, MCP write split, gazetteer promotion path, line-ending trust note.

**Covered in part:** evidence/dispatch, reports, playground API, dbt/evals/agent-patterns, attestation consumers, CI gates, operator docs, a sample of tests.

**Not opened:** `experiments/` (264 files), `eval/` caches (959), `documentation/` corpus (92), `archive/` (42), most of `scripts/` (175), most of `tests/` (421), `services/`, causal and calibration internals, playground UI, TypeScript/Java attestation verifiers. No conclusion is drawn about those parts.

**Assumed:** hosted playground and PyPI were not exercised; findings are from source at this revision. Passing tests were treated as claims, not as proof the idea is right.

Frozen historical evidence, including `archive/`, `experiments/`, `benchmark_results/`, SHA-256-locked `documentation/01_sources/`, and dated `eval/results/` snapshots, was left untouched.

---

## Findings, ranked by harm

### F1. Flagship receiver replay cannot replay a rule-backed invoice repair

**Shown.** Writer path uses `policy.active_rules`. Proof stores only `rule_id` and `calibration_digest`. `verify_invoice_evidence_proof(..., active_rules=())` defaults to no rules. CLI `dataforge attest verify-invoice` never passes rules and has no option to supply them.

The integration test for `minor_to_major_scale` only previews. A receiver following the spec (“original CSV, delivered CSV, issuer export, no journal”) cannot reconstruct a rule transform. Spec: [specs/SPEC_invoice_evidence_v2.md](../specs/SPEC_invoice_evidence_v2.md). Code: [dataforge/cli/attest.py](../dataforge/cli/attest.py), [dataforge/invoice_proof.py](../dataforge/invoice_proof.py).

**Harms:** invoice controller and receiver; PRODUCT §12 receiver-verification gate.

### F2. Two of five guarded-rule templates do not do what the spec says

**Shown.** [specs/SPEC_guarded_repair_rules.md](../specs/SPEC_guarded_repair_rules.md) says `cutoff_revision_select` selects an authorized revision, and `fx_convert_dated` makes output currency `to_currency`.

- `cutoff_revision_select` always returns `None` in `_transform_row`. Spec parameters `key_columns` and `revision_column` are not on `GuardedRule`. Identity columns cannot be targets. No test names this template.
- FX updates currency only on in-memory `effective_rows`. Writes emit `ApprovedEdit(..., column="amount")` only. Delivered CSV can keep the old currency with a converted amount. Replay uses the same amount-only edits, so the proof can still pass. No test names `fx_convert_dated`.

**Harms:** anyone using those templates on the flagship path.

### F3. The core cannot name the record, only the row

**Shown.** Repair, approved CSV batches, and detectors address `(row index, column)`. Invoice close uses a business key, then converts to a row index for the write. Schema has no units, no edition-as-of, no credit/status, no second table. Dates, bools, and UUIDs are not encodable; declaring them confers no authority.

**Harms:** operators whose world is records, not positions. A re-sorted file is a different set of targets.

### F4. Several write and recovery regimes share words, not one idea

**Shown.** CSV repair re-serializes and rewrites CRLF ([docs/trust/apply-rewrites-line-endings.md](../docs/trust/apply-rewrites-line-endings.md)). Invoice/evidence CSV writes can preserve untouched tokens (`preserve_fields=True`). DuckDB repair commits, then appends the applied journal event, with no `pending_write`. Approved DuckDB undo is cell-level and takes no file lock. Dispatch evidence writes through approved batch without `SafetyFilter`. Reports stage through `verify_and_apply`.

**Harms:** operators who learn one recovery story; Windows CSV reviewers; anyone using deferred DuckDB repair.

### F5. `proven` still reads as world truth

**Shown.** `verification_strength_for` returns `proven` for every `deterministic` provenance, schema or not. Write-time `enforce_constraint_checkable_only` blocks distributional detectors, so the live write hole is closed. Receipts and certificates still use a word the vocabulary comments themselves retract.

**Harms:** auditors and receivers.

### F6. One issue per cell hides a second fault

**Supported.** `run_all_detectors` keeps one issue per cell; repair routes only by that type. A missing sentinel and an FD violation on the same cell cannot both be told.

### F7. Schema load can silently drop a constraint the operator wrote

**Supported.** [dataforge/cli/common.py](../dataforge/cli/common.py) `schema_from_mapping` continues past malformed list items. Premise projection is strict. Attestation can embed the raw file beside a parsed premise.

### F8. Playground preview confirms escalations the CLI dry-run would hold

**Shown.** [playground/api/app.py](../playground/api/app.py) sets `confirm_escalations=True` when the client omits the flag. Playground does not write. Preview can still disagree with `dataforge verify-apply --dry-run`.

### F9. Apply-time conservation allows emptying every populated cell

**Shown.** [dataforge/engine/repair.py](../dataforge/engine/repair.py) calls conservation with `allow_new_nulls=True` and `max_new_null_fraction=1.0`. The conservation module’s own story is that null-flooding is an attack.

### F10. Operator-facing docs still describe an older product

**Shown.** Root [ARCHITECTURE.md](../ARCHITECTURE.md) lists public commands as `profile`, `repair`, `revert`, `audit`, `bench`, `watch`, `release` and omits qualified `verify-apply` and the batch quartet. [THREAT_MODEL.md](../THREAT_MODEL.md) scope omits exact batch and `verify-apply`. [CHANGELOG.md](../CHANGELOG.md) heading disagrees with ADR 0005. Spec drafts for detectors, safety, SMT, and transactions lag the code. v2 spec example includes `replies_dir`, which the authorization model forbids.

### F11. Invoice close cannot say a credit, a partial payment, or a cancelled invoice

**Supported** as a scope ceiling, not a silent bug. Amounts must be nonnegative. Cancelling-total detection records telemetry and can still apply. PRODUCT §12 names cancelling-total traps as a safety case.

**Struck after checking:** gazetteer promotion of a matching lookup to `deterministic` is intentional governed-reference authority, covered by tests. Revert refusing later edits is fail-closed recovery, not a defect. Weak `not_null` / `unique` authority is disclosed. ADR 0002’s `pyproject.toml` wording drift is already gone.

---

## What is sound and must be preserved

- Writes default off. Mined constraints do not grant writes.
- Column-scoped authority as a pure function of the published premise.
- Primitive gates: proven-only, constraint-checkable detectors, stale-byte refusal, snapshot before mutate.
- Differential SMT + Direct, fail-closed; UNKNOWN does not become ACCEPT.
- CSV repair snapshot and post-hash revert, including legacy v1 journals.
- Exact approved batches: digest confirmation, old-value check, refuse undo after a later edit.
- Invoice v1: unique keys, issuer digest, edition, hold the whole file, journal-free byte replay.
- Abstention and detection-versus-correction as first-class outcomes.
- Honesty doctrine and frozen historical evidence.
- String-preserving CSV `Table` on the CLI path.

---

## The design in which this world looks plain

One repair is: an authorized change to a **named record**, justified by **named evidence of a named edition**, written so untouched tokens survive, recovered as an edition, and checkable by a receiver from published inputs alone.

Constraint repair is the special case where the evidence is a declared rule that uniquely determines the value. Invoice close is the special case where the evidence is an issuer export. Approved batch is the special case where the evidence is the operator’s own reviewed replacement.

What cannot be done: proving a value true when neither a unique rule nor an authorized source determines it. The honest output there remains hold.

Farthest reachable point this session can carry: make every current write path tell that one story at the seams that already exist, without widening authority.

---

## Repairs proposed, in order

Each stage is separately revertible. Checks that could fail are named. None of these repairs is started by this record.

1. **Record the map.** Write `review/REVIEW_RECORD.md` with this map, coverage, findings, and open questions. Check: the file exists and names revision `9626fb64a8c37323fac3fccc390d59d5933b46b4`.

2. **Make flagship rules and receiver replay tell the truth.** Either implement `cutoff_revision_select` and persist FX currency, or withdraw those templates from the allowed set and the spec until they exist. Bind executable rules into the proof or require the receiver to supply the same rules, and make `attest verify-invoice` do that. Check: a rule-backed apply replays through the documented CLI; FX cannot leave currency unchanged; cutoff either selects or is unloadable.

3. **One CSV write that preserves untouched bytes.** Use the existing field-preserving patch for qualified CSV repair, not only invoice/evidence. Check: a one-cell repair on a CRLF fixture changes only that cell’s bytes; revert still restores the snapshot.

4. **Name records where the file already has a key.** Keep row index as the physical address; require or record a business key when the operator declares one. Check: a reordered file with the same keys cannot silently retarget a repair.

5. **One recovery status for interrupted writes.** DuckDB repair journals the applied event in the same uncertainty window as CSV, or refuses apply until that is true. Check: crash after commit cannot leave a mutated relation with `applied=false` and no pending marker.

6. **Say what `proven` means on the receipt.** Keep the write gates. Change the human and certificate wording so `proven` means checkable against the stated premise, not true in the world. Check: a deterministic FD write still applies; the receipt no longer claims world truth.

7. **Align living docs to `support.json` and the code.** Architecture command list, threat-model scope, changelog heading, stale specs, v2 example. Check: generated reference and support matrix remain the source of command status.

8. **Leave a machine check for the map’s rules.** Examples: every allowed rule template has a test that would fail if the transform is a no-op; receiver CLI replay uses the same rules as the writer; qualified CSV apply does not rewrite unrelated line endings.

**Refused for now:** widening auto-apply; treating mined constraints as authority; opening production, credentials, or real user data; deleting frozen evidence; Reviews 2 and 3 in this same pass; rewriting the whole engine before the flagship lies are closed.

---

## Questions only the owner can settle

1. After approval, should stage 2 **implement** FX and cutoff, or **withdraw** them from the flagship until they can be proven?
2. Is invoice close now the center of the product, with cell repair as one evidence kind, or should cell repair remain the center and invoice stay a bounded track?

Until those answers exist, later work should assume: withdraw a template that cannot be made true quickly; keep invoice as the flagship track without rewriting the qualified CSV engine’s authority model.

---

## What Review 2 and Review 3 should try to break

These attacks are recorded for later reviews. They were not run in this pass.

- Rule-backed invoice apply, then receiver replay with only the documented files.
- FX and cutoff authorizations, if those templates remain loadable.
- CRLF apply diff versus invoice preserve-fields apply on the same file.
- DuckDB repair kill between COMMIT and journal append.
- Playground verify-fixes preview versus CLI dry-run on the same fixes.
- A cell that is both missing and FD-inconsistent.
- Schema YAML with one malformed constraint beside valid ones.

---

## Coverage mark for this session

Review 1 is **begun, not finished**. Core write, authority, invoice, and recovery seams were read. Experiments, eval caches, the documentation corpus, most tests, and most scripts were not opened. Those stay unmarked until a later pass continues from this record.

Revision named by this record: `9626fb64a8c37323fac3fccc390d59d5933b46b4`.
