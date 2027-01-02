# SPEC: Constitutional Safety Filter

> Status: Draft (aligned to current 0.1.6 code)
> Owner: @pranesh
> Last updated: 2027-01-02

Command qualification status is [docs/operator/support.json](../docs/operator/support.json).
Safety evaluation is a write gate. It does not grant authority that a declared
schema or operator approval did not already supply.

## 1. Purpose (2 sentences)

Constitutional safety sits between proposed repairs and applied repairs. Every
candidate fix is evaluated locally, without LLM calls, against a named-rule
constitution that can allow, escalate, or deny it.

## 2. Outcomes (measurable, binary pass/fail)

- [x] The default constitution parses into compiled named-callable rules with no `eval()` or free-form code.
- [x] `SafetyFilter.evaluate()` returns exactly one of `ALLOW`, `ESCALATE`, or `DENY` for a single candidate fix.
- [x] PII writes are denied by default and only proceed when `allow_pii` and `confirm_pii` are both present.
- [x] Row-deletion proposals are denied.
- [x] Declared primary-key edits are denied.
- [x] Aggregate-sensitive edits escalate unless `confirm_aggregate_break` (or the deprecated blanket alias) is set.
- [x] Live LLM-originated values escalate unless `confirm_untrusted_write` is set.
- [x] Prompt-injection text escalates unless `confirm_injection_text` is set.
- [x] Batches rewriting more than 100 cells escalate unless `confirm_high_volume` is set.
- [x] Conflicting writes to the same cell with different values are denied.
- [x] Minimal-edit scoring prefers the smallest Levenshtein-distance candidate when candidates are otherwise tied.
- [x] The adversarial suite contains at least 50 hand-written attack fixtures and achieves 100% `DENY`.
- [x] Benign near-miss fixtures produce < 3% false-positive `DENY`.

## 3. Scope

**IN**:
- Constitution YAML parser and named predicate/scorer registry
- Shipped default constitution at `dataforge/safety/constitutions/default.yaml` with hard / soft-confirm / soft-prefer tiers
- Single-fix safety evaluation (`evaluate`) and batch conflict / volume detection (`evaluate_batch`)
- Typed `SafetyContext` with one confirmation flag per independently motivated rule
- Deprecated `confirm_escalations` alias covering `confirm_untrusted_write`, `confirm_high_volume`, `confirm_aggregate_break`, and `confirm_injection_text` only — never `confirm_pii`
- Adversarial and benign fixture suites

**OUT**:
- LLM-based policy reasoning
- Automatic constitution generation
- Warehouse-specific policy packs
- Human approval storage beyond per-command flags / prompts
- Exact approved-batch authorization (that writer uses a private reviewed digest, not detector safety evaluation)

## 4. Constraints

- Compatibility: Python 3.11 / 3.12 on Linux, macOS, and Windows.
- Backward compatibility: existing repair flows continue to import `SafetyFilter` from `dataforge.safety`.
- Safety invariant: no applied CSV repair or `verify-apply` fix bypasses the safety layer.
- All safety evaluation is local CPU work only.
- Confirming an escalation does not make a proposal correct.

## 5. Prior decisions (locked — require new spec to change)

- Constitution rules are named-callable-only; YAML never contains executable Python.
- `NO_PII_OVERWRITE` is a hard rule with a documented override + confirmation path.
- `NO_AGGREGATE_BREAK` uses explicit schema metadata (`aggregate_dependencies`) rather than heuristics.
- `MINIMAL_EDIT` is a scorer / tie-breaker, not a deny rule.
- Granular confirmation flags replaced the single `confirm_escalations` boolean on 2026-08-29; the alias remains through 0.1.x (ADR 0005) and is targeted for removal in 0.2.0.
- Canonical constitution lives under `dataforge/safety/constitutions/`; a root `constitutions/default.yaml` decoy is forbidden.

## 6. Task breakdown (atomic sub-tasks)

### 6.1 Constitution parser
- Acceptance: invalid predicate ids fail closed with a clear error; default constitution loads successfully.
- Depends on: none

### 6.2 Typed safety evaluation
- Acceptance: `evaluate(fix, schema, context)` returns `ALLOW`, `ESCALATE`, or `DENY` with a human-readable reason and matching `rule_ids`.
- Depends on: 6.1

### 6.3 Batch conflict detection
- Acceptance: conflicting writes to the same `(row, column)` with different values are denied; high-volume batches escalate unless confirmed.
- Depends on: 6.1

### 6.4 Rule-specific behavior
- Acceptance: PII overwrite, row delete, primary-key edit, aggregate escalation, untrusted write, injection text, and minimal-edit preference all pass their toy cases.
- Depends on: 6.2

### 6.5 Adversarial and benchmark suites
- Acceptance: at least 50 attack fixtures, 50 benign fixtures, and the robustness gate all pass.
- Depends on: 6.2, 6.3, 6.4

## 7. Verification

- Unit tests: `tests/unit/test_safety_constitution.py`, `tests/unit/test_safety_filter.py`
- Adversarial tests: `tests/adversarial/test_constitution_robustness.py`
- Coverage of every constitution rule: `scripts/ci/check_repo_hygiene.py`

## 8. Acceptance gate (ALL must be TRUE to mark SPEC complete)

- [x] All Section 2 outcomes are met.
- [x] All Section 6 tasks have "passes".
- [x] No test in `tests/regression/` fails.
- [x] The default constitution ships with the required rules and fixtures.

## Appendix A — Toy cases (write the FIRST failing tests from these)

### Case A.1: PII overwrite denied by default
Input:
```python
fix = ProposedFix(
    fix=CellFix(row=0, column="phone_number", old_value="2175550101", new_value="", detector_id="type_mismatch"),
    reason="Normalize sentinel",
    confidence=0.9,
    provenance="deterministic",
)
schema = Schema(columns={"phone_number": "str"}, pii_columns={"phone_number"})
context = SafetyContext()
```
Expected output: `DENY`
Reasoning: default safety posture must block PII writes.

### Case A.2: Aggregate-sensitive edit escalates
Input:
```python
schema = Schema(
    columns={"amount": "float"},
    aggregate_dependencies=(
        AggregateDependency(source_column="amount", aggregate="sum", target_column="total_amount"),
    ),
)
```
Expected output: `ESCALATE`
Reasoning: aggregate-sensitive edits require explicit confirmation.

### Case A.3: Minimal edit wins
Input: two valid candidate fixes for the same issue, `"102"` and `"101"`, from original `"1020"`.
Expected output: the candidate with the smaller Levenshtein distance is chosen.
Reasoning: preference rules should be deterministic and local.

### Case A.4: Row delete denied
Input: a candidate fix with `operation="delete_row"`.
Expected output: `DENY`
Reasoning: applied repair allows only cell updates.
