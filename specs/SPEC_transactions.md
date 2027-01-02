# SPEC: Transactions and Repair Pipeline

> Status: Draft (aligned to current 0.1.6 code)
> Owner: @pranesh
> Last updated: 2027-01-02

Command qualification status is [docs/operator/support.json](../docs/operator/support.json).
Qualified CSV recovery is `audit` plus `revert`. Exact approved batches use
`batch-status` and `undo-batch`; they are a different journal.

## 1. Purpose (2 sentences)

Reversible CSV repair runs through `dataforge repair` and `dataforge verify-apply`,
with recovery through `dataforge revert` and inspection through `dataforge audit`.
Every applied repair is journaled with an immutable source snapshot, and every
revert restores the exact original bytes when the current file still matches the
recorded post-state.

## 2. Outcomes (measurable, binary pass/fail)

- [x] `dataforge repair <path> --dry-run` renders proposed fixes and writes nothing.
- [x] `dataforge verify-apply <path> --fixes <json> --dry-run` evaluates supplied fixes and writes nothing.
- [x] `dataforge repair <path> --apply` and `dataforge verify-apply ... --apply` write a transaction journal and source snapshot before modifying the CSV.
- [x] `dataforge.engine.repair.run_repair_pipeline()` exposes the public repair pipeline used by non-CLI backends.
- [x] `dataforge.engine.repair.verify_and_apply()` is the public entry for externally proposed fixes.
- [x] `dataforge revert <txn_id>` restores the exact original bytes and verifies the original SHA-256 when the current file matches the recorded post-state.
- [x] Transaction logs are append-only JSONL with a schema-version field on every event.
- [x] Newly written transaction logs use a v2 local hash chain and `dataforge audit <txn_id>` verifies event order, payload hashes, and replay.
- [x] `dataforge audit <txn_id> --recovery` inspects interrupted writes and holds further mutation of the same target until reconciled.
- [x] Legacy v1 journals remain readable as `legacy_unverified` and stay revertible when bytes match.
- [x] Deterministic repairers never call the LLM provider unless `--allow-llm` is set.
- [x] All Appendix A toy cases pass, including apply -> revert byte-identity round-trip.

## 3. Scope

**IN**:
- `CellFix` and `RepairTransaction` Pydantic models
- Append-only per-transaction JSONL journal at `.dataforge/transactions/<txn_id>.jsonl`
- Local tamper-evident v2 event hash chain for newly written transaction logs
- Immutable source snapshot persisted before apply
- `pending_write` hold across replacement, independent readback, and acknowledgement
- `repair` and `verify-apply` CLI with `--dry-run` and `--apply`
- Public engine API: `RepairPipelineRequest`, `RepairPipelineResult`, `RepairReceipt`, and `verify_and_apply`
- `revert` CLI with post-state hash guard
- `audit` CLI with v2 hash-chain verification, `--recovery`, and legacy v1 unverified status
- Safety and differential verification on the apply path
- Property test proving exact byte restoration after revert

**OUT** (explicitly excluded, to prevent scope creep):
- Exact approved-batch journals (those use `approve-batch` / `apply-batch` / `undo-batch`)
- Invoice, dispatch-evidence, and report publication machines
- Warehouse / dbt / remote-table repair as a qualified detector-driven writer
- Parallel or streaming repair
- Claiming that qualified CSV apply preserves unrelated source tokens or original line endings; revert restores snapshot bytes, and apply currently re-serializes the table

## 4. Constraints

- Compatibility: Python 3.11 and 3.12; Windows / macOS / Linux.
- Safety invariant: apply path must flow through Safety -> Verifier -> Transaction -> File write.
- Apply invariant: source-path locking, stale-source detection, immutable snapshot creation, and atomic same-directory replacement are required for every source mutation.
- Journal format: `.jsonl` rather than mutable single-file JSON.
- Exact restore guarantee: revert is snapshot-based, not pandas inverse-write based.
- Revert refuses a later independent edit. Recovery never destroys a post-state that no longer matches the journal.

## 5. Prior decisions (locked — require new spec to change)

- Transaction-first ordering is non-negotiable for applied repairs.
- All deterministic repairers are deterministic-provenance; only explicit `--allow-llm` may introduce LLM fallback. Deterministic provenance means the PROCEDURE is deterministic, not that the write is permitted: write authority is `CONSTRAINT_CHECKABLE_DETECTORS`, currently `fd_violation` and `missing_value`.
- Revert must refuse if the current file hash does not match the recorded post-state hash.
- Byte-identical restore is guaranteed by restoring an immutable snapshot of the source bytes.
- `LEGACY_UNVERIFIED` v1 journals remain supported permanently for read-only audit and byte-checked revert (ADR 0005).

## 6. Task breakdown (atomic sub-tasks)

### 6.1 Transaction models
- Acceptance: `RepairTransaction` validates `txn_id`, UTC timestamps, SHA-256 fields, and `CellFix` payloads.

### 6.2 Append-only journal
- Acceptance: created / applied / reverted events replay into the latest transaction state without mutating older entries.

### 6.3 Revert flow
- Acceptance: revert restores snapshot bytes, verifies `source_sha256`, refuses when the current file hash differs from recorded post-state, and refuses tampered v2 transaction logs before mutation.

### 6.3a Transaction audit verification
- Acceptance: new v2 events record `event_index`, `previous_event_sha256`, and `event_sha256`; `dataforge audit <txn_id>` exits 0 only for verified v2 logs and reports legacy v1 logs as `legacy_unverified`. `--recovery` reports pending or interrupted writes.

### 6.4 Repairers
- Acceptance: deterministic repairers emit `ProposedFix` values; fd-violation repairer uses majority rules. LLM fallback is opt-in.

### 6.5 CLI repair / verify-apply / revert / audit
- Acceptance: dry-run shows proposed fixes and writes nothing; apply writes journal+snapshot before mutation; revert resolves `txn_id` and restores bytes; audit verifies the chain.

### 6.6 Safety and verifier gates
- Acceptance: apply path calls `SafetyFilter` and differential verification before any disk mutation.

### 6.7 Public backend engine
- Acceptance: CLI-compatible repair behavior is available through `run_repair_pipeline(request)` and supplied-fix behavior through `verify_and_apply` without API/MCP callers importing private CLI helpers.

### 6.8 Atomic apply and source locking
- Acceptance: apply rejects stale source bytes, duplicate transaction ids fail before mutation, journal-append crashes restore original bytes or leave a pending marker, and concurrent source mutations are serialized by a source-path lock.

## 7. Verification

- Unit tests: `tests/unit/test_transactions.py`, `tests/unit/test_transaction_audit.py`, `tests/unit/test_repairers.py`, `tests/unit/test_cli_repair.py`, `tests/unit/test_cli_verify_apply.py`
- Engine tests: `tests/unit/test_engine_repair.py`, `tests/unit/test_verify_and_apply.py`
- Recovery tests: `tests/unit/test_legacy_journal_revert.py`, `tests/unit/test_engine_repair.py` (pending-write hold)
- Property tests: `tests/property/test_revert_is_bytes_identical.py`

## 8. Acceptance gate (ALL must be TRUE to mark SPEC complete)

- [x] All Section 2 outcomes are met.
- [x] All Section 6 tasks have "passes".
- [x] No test in `tests/regression/` fails.
- [x] `DECISIONS.md` has an entry for transaction-first ordering.

## Appendix A — Toy cases (write the FIRST failing tests from these)

### Case A.1: RepairTransaction identifier format
Input:
```python
RepairTransaction(
    txn_id="txn-2026-04-20-a1b2c3",
    created_at=datetime.now(timezone.utc),
    source_path="/tmp/data.csv",
    source_sha256="a" * 64,
    source_snapshot_path="/tmp/.dataforge/snapshots/txn-2026-04-20-a1b2c3.bin",
    fixes=[],
    applied=False,
)
```
Expected output: model constructs successfully.
Reasoning: guards the public transaction identifier contract.

### Case A.2: Append-only replay
Input: a JSONL log with `created`, `applied`, and `reverted` events for one `txn_id`.
Expected output: replayed transaction has `applied=True`, `post_sha256` set, and `reverted_at` populated.
Reasoning: proves the journal is append-only and state is derived by replay.

### Case A.3: Revert refuses on post-state hash mismatch
Input: a recorded transaction whose current source file bytes do not match `post_sha256`.
Expected output: revert raises a clear error and leaves the file untouched.
Reasoning: avoids clobbering user edits made after apply.

### Case A.4: Decimal-shift repair is deterministic
Input: a `decimal_shift` Issue with `expected="102"` on a row whose current value is `"1020"`.
Expected output: `ProposedFix.fix.new_value == "102"` and `provenance == "deterministic"`.
Reasoning: deterministic repairers do not spend provider quota. Write authority is a separate gate; `decimal_shift` is not in `CONSTRAINT_CHECKABLE_DETECTORS`.

### Case A.5: FD violation majority-rule repair
Input:
```python
pd.DataFrame({"code": ["A", "A", "A"], "name": ["Alpha", "Alpha", "Beta"]})
```
Schema: `functional_dependencies: [{determinant: [code], dependent: name}]`
Expected output: row 2 proposes `"Alpha"` deterministically.
Reasoning: deterministic majority rules should handle the common case without the LLM.

### Case A.6: Apply -> revert round-trip
Input: a small CSV, at least one valid `CellFix`, and a full apply followed by revert.
Expected output: `sha256(reverted_file_bytes) == sha256(original_file_bytes)` and `reverted_file_bytes == original_file_bytes`.
Reasoning: the headline guarantee is byte-identical restoration from the snapshot.

### Case A.6a: Tampered transaction log is refused
Input: apply a repair, edit the JSONL transaction payload without updating the
event hash, then run `dataforge audit <txn_id>` and `dataforge revert <txn_id>`.
Expected output: audit reports `tampered`; revert refuses before mutating the
source file.
Reasoning: the local audit claim requires tamper-evident transaction evidence.

### Case A.7: Stale-source apply is refused
Input: detect fixes against source bytes, edit the CSV before apply, then call apply with the old source bytes.
Expected output: apply raises a clear stale-source error and writes no transaction-applied event.
Reasoning: prevents a verified repair from being applied to a different file state.

### Case A.8: Apply crash restores bytes
Input: force the journal-applied append to fail after file mutation.
Expected output: source bytes equal the pre-apply bytes, or a pending marker holds further writes until recovery inspects the target.
Reasoning: protects local-first trust when the process fails mid-transaction.
