# SPEC: Detectors

> Status: Draft (aligned to current 0.1.6 code)
> Owner: @pranesh
> Last updated: 2027-01-02

Command qualification status is [docs/operator/support.json](../docs/operator/support.json).
Detector write authority is [docs/docs/detectors.md](../docs/docs/detectors.md),
generated from `IssueTypeLiteral` and `CONSTRAINT_CHECKABLE_DETECTORS`.

## 1. Purpose (2 sentences)

Pure, LLM-free detection of data-quality issues in tabular data. Each detector
examines a `TableLike` table (CLI CSV reads use string-preserving `Table`;
pandas `DataFrame` remains accepted) and returns typed `Issue` objects
describing anomalies, their location, severity, and human-readable explanations.

## 2. Outcomes (measurable, binary pass/fail)

- [x] `Issue` Pydantic model validates all required fields and rejects invalid ones.
- [x] `Severity` enum has exactly 3 members: SAFE, REVIEW, UNSAFE.
- [x] `Detector` protocol is implementable by any class with `detect(df, schema) -> list[Issue]`.
- [x] `TypeMismatchDetector.detect()` finds numeric-in-string and string-in-numeric anomalies.
- [x] `DecimalShiftDetector.detect()` flags values that are 10x/100x/0.1x the column distribution.
- [x] `FDViolationDetector.detect()` flags rows violating declared functional dependencies.
- [x] `run_all_detectors()` returns one issue per cell from the default ensemble.
- [x] All toy cases in Appendix A pass.
- [x] Detection and write authority stay separate: only `fd_violation` and `missing_value` are in `CONSTRAINT_CHECKABLE_DETECTORS`.

## 3. Scope

**IN**:
- `Issue` model with row, column, issue_type, severity, confidence, expected, actual, reason
- `Severity` enum: SAFE, REVIEW, UNSAFE
- `Schema` model in `dataforge.verifier.schema`: column types, functional dependencies, and the other declared constraint kinds
- `Detector` protocol with `detect(df, schema) -> list[Issue]` over `TableLike`
- Default ensemble: `type_mismatch`, `decimal_shift`, `fd_violation`, `format_violation`, `missing_value`, `categorical_normalization`, `outlier`, `duplicate_row`, `time_format_cruft`, `date_transposition`, `entity_consensus`
- Opt-in `semantic_domain_violation` (`SemanticDomainDetector`); absent from the default ensemble because it needs a fetched, hash-verified artifact
- Closed `IssueTypeLiteral` vocabulary of twelve families
- `run_all_detectors()`: one issue per cell, ranked by `(tier, severity, confidence, registration order)`

**OUT** (explicitly excluded, to prevent scope creep):
- LLM-based detection (detectors are pure)
- Treating detection as write authority
- Repair proposals (that's the repairer layer)
- PII detection as a detector family (PII is a schema policy marker)
- Using mined constraints as write authority

## 4. Constraints

- Compatibility: Python 3.11 / 3.12, works on Linux / macOS / Windows.
- Backward compatibility: must not break existing regression tests.
- No LLM calls: detectors are pure functions over data.
- CLI CSV path preserves identifier spelling, including leading zeros, by reading strings.
- One issue per cell: a second fault on the same cell is not reported once another detector owns it.

## 5. Prior decisions (locked — require new spec to change)

- Detectors receive `TableLike` (not raw file paths) — separation of I/O.
- CSV loading uses string cells by default to avoid type coercion artifacts.
- 3-tier severity (SAFE/REVIEW/UNSAFE) per DECISIONS.md entry.
- `issue_type` is a Literal string, not a free-form field — enforces closed vocabulary.
- Tier is cell-ownership precedence, not write authority.
- Write authority is `CONSTRAINT_CHECKABLE_DETECTORS`, currently `fd_violation` and `missing_value` only.
- `time_format_cruft` is a separate issue type from `format_violation` because `Issue.expected` means a substitutable value in one case and a shape mask in the other.

## 6. Task breakdown (atomic sub-tasks)

### 6.1 Issue and Severity models
- Acceptance: `Issue(row=0, column="a", issue_type="type_mismatch", severity=Severity.REVIEW, confidence=0.9, actual="foo", reason="bar")` constructs without error; invalid fields raise `ValidationError`.
- Depends on: none

### 6.2 Schema model
- Acceptance: `Schema(columns={"a": "int", "b": "str"}, functional_dependencies=[FunctionalDependency(determinant=("zip",), dependent="city")])` constructs.
- Depends on: none

### 6.3 Detector protocol
- Acceptance: a class implementing `detect(df, schema) -> list[Issue]` is accepted by structural subtyping checks.
- Depends on: 6.1

### 6.4 TypeMismatchDetector
- Acceptance: all Appendix A type_mismatch cases pass.
- Depends on: 6.1, 6.3

### 6.5 DecimalShiftDetector
- Acceptance: all Appendix A decimal_shift cases pass.
- Depends on: 6.1, 6.3

**Current scope.** Declared keys, unique fields and references are excluded. Integral progressions, padded codes and identity labels provide additional conservative guards. A scale change shared with a second field can preserve an observed rate. The detector also checks exact multiplication up to a constant unit conversion across three fields, withholding flagged rows during discovery. An intact formula can challenge a proposed edit and confers no authority. For two flagged fields, a change that would move their ratio outside the range of unflagged observations is also suspect when the original ratio fits. Decimal suggestions retain the input scale and any additional digits needed for exact representation. The guard can suppress a genuine error, especially on sparse or coincidentally correlated measurements. A residual decimal anomaly is a review signal. `decimal_shift` is not in `CONSTRAINT_CHECKABLE_DETECTORS`.

### 6.6 FDViolationDetector
- Acceptance: all Appendix A fd_violation cases pass.
- Depends on: 6.1, 6.2, 6.3

**Literal gaps.** A blank takes precedence over a peer vote when the missing-value detector fires. The default schema-free file path searches the original snapshot for single columns and pairs. Matching uses exact tuples. Duplicate records count once. A candidate needs repeated examples of different outcomes and repeated support for this cell. A more specific pair needs counterexamples to each simpler grouping. When a pair conflicts, a context can still qualify if the other field predicts across the entire context without contradiction. Disagreement or inadequate local support prevents a recommendation. A bounded search abstains before partial enumeration. The bound and supported key sizes are computational limits, never evidence of certainty.

For an already flagged numeric or format anomaly, a missing decimal separator is considered only if a single observed spelling restores the digits and the eligible peer groups agree. These discoveries reach the review queue without entering the executable patch. Declared blank repairs use original witnesses, and coupled repairs must pass joint verification. After authority and calibration holds, verification runs again on the exact retained edits against the original snapshot. See `tests/unit/test_evidence_blanks.py`. Schema-free FD search may inform review; it does not grant write authority.

### 6.7 run_all_detectors convenience function
- Acceptance: returns one issue per cell. When several detectors flag the same cell, keep the issue with the best `(tier, severity, confidence, registration order)` rank, then sort the survivors by severity then confidence.
- Depends on: 6.4, 6.5, 6.6
- Tier 0 issue types: `type_mismatch`, `decimal_shift`, `fd_violation`. Remaining default-ensemble types are tier 1. `entity_consensus` on a blank cell is demoted so a declared missing-value derivation can own the cell.

### 6.8 Remaining default and opt-in families
- Acceptance: `missing_value`, `format_violation`, `categorical_normalization`, `outlier`, `duplicate_row`, `time_format_cruft`, `date_transposition`, and `entity_consensus` emit their closed issue types. `SemanticDomainDetector` emits `semantic_domain_violation` only when constructed with a verified artifact.
- Write path: only `fd_violation` and `missing_value` may auto-apply, and only from a declared functional dependency. Other families are detection-only or calibration-bound review.

## 7. Verification

- Unit tests: `tests/unit/test_base.py`, `tests/unit/test_type_mismatch.py`, `tests/unit/test_decimal_shift.py`, `tests/unit/test_fd_violation.py`
- Integration tests: `tests/unit/test_cli_profile.py` (end-to-end through CLI)
- Generated detector table: `scripts/ci/generate_docs_reference.py` and `docs/docs/detectors.md`
- Property tests: covered indirectly by repair/revert and reward property tests
- Benchmarks: detector-specific benchmarks remain future work; current benchmark coverage runs through `dataforge bench`

## 8. Acceptance gate (ALL must be TRUE to mark SPEC complete)

- [x] All Section 2 outcomes are met.
- [x] All Section 6 tasks have "passes".
- [x] No test in `tests/regression/` fails.
- [x] `DECISIONS.md` has an entry for severity tiers.
- [x] `test_map.json` has entries for all detector source files.

## Appendix A — Toy cases (write the FIRST failing tests from these)

### Case A.1: type_mismatch — numeric value in string column
Input:
```python
pd.DataFrame({"name": ["Alice", "Bob", "12345", "Diana"]})
```
Expected output:
```python
[Issue(row=2, column="name", issue_type="type_mismatch", severity=Severity.REVIEW,
       confidence=0.85, actual="12345", reason="Value '12345' looks numeric in predominantly string column 'name'")]
```
Reasoning: a pure-numeric value in a column where 3/4 values are non-numeric strings signals data entry error or column misalignment.

### Case A.2: type_mismatch — string value in numeric column
Input:
```python
pd.DataFrame({"age": ["25", "30", "N/A", "40"]})
```
Expected output:
```python
[Issue(row=2, column="age", issue_type="type_mismatch", severity=Severity.REVIEW,
       confidence=0.90, actual="N/A", reason="Value 'N/A' is non-numeric in predominantly numeric column 'age'")]
```
Reasoning: `"N/A"` is a common sentinel that breaks downstream numeric operations. The detector should flag it.

### Case A.3: type_mismatch — clean column produces no issues
Input:
```python
pd.DataFrame({"score": ["95", "87", "92", "78"]})
```
Expected output: `[]`
Reasoning: all values are numeric strings — no type mismatch. A false positive here would erode trust.

### Case A.4: decimal_shift — 10x outlier in numeric column
Input:
```python
pd.DataFrame({"price": [100.0, 105.0, 98.0, 1020.0, 103.0]})
```
Expected output:
```python
[Issue(row=3, column="price", issue_type="decimal_shift", severity=Severity.REVIEW,
       confidence=...,  # >= 0.8
       actual="1020.0", expected="102.0",
       reason="Value 1020.0 in column 'price' appears to be ~10x the typical value (median ~103.0)")]
```
Reasoning: 1020 / 103 ~ 9.9, close to 10x. This is the canonical decimal-point-shift pattern.

### Case A.5: decimal_shift — 0.01x outlier (divide instead of multiply)
Input:
```python
pd.DataFrame({"salary": [50000, 48500, 52100, 501, 49800]})
```
Expected output:
```python
[Issue(row=3, column="salary", issue_type="decimal_shift", severity=Severity.REVIEW,
       confidence=...,  # >= 0.8
       actual="501", expected="50100",
       reason="Value 501 in column 'salary' appears to be ~0.01x the typical value (median ~49800)")]
```
Reasoning: 501 / 49800 ~ 0.01. The expected correction is 501 * 100 = 50100.

### Case A.6: decimal_shift — no outliers in uniform column
Input:
```python
pd.DataFrame({"score": [88, 92, 85, 90, 87]})
```
Expected output: `[]`
Reasoning: all values are within normal range. No power-of-10 shift detected.

### Case A.7: fd_violation — zip_code determines city
Input:
```python
pd.DataFrame({
    "zip_code": ["10001", "10001", "90210", "90210"],
    "city":     ["New York", "Manhattan", "Beverly Hills", "Beverly Hills"],
})
```
Schema: `functional_dependencies: [{determinant: [zip_code], dependent: city}]`
Expected output:
```python
[
    Issue(row=0, column="city", issue_type="fd_violation", severity=Severity.UNSAFE, ...),
    Issue(row=1, column="city", issue_type="fd_violation", severity=Severity.UNSAFE, ...),
]
```
Reasoning: zip_code "10001" maps to two different cities. Both rows in the violating group are flagged.

### Case A.8: fd_violation — consistent mapping produces no issues
Input:
```python
pd.DataFrame({
    "provider_id": ["P1", "P1", "P2", "P2"],
    "hospital":    ["General", "General", "St. Mary", "St. Mary"],
})
```
Schema: `functional_dependencies: [{determinant: [provider_id], dependent: hospital}]`
Expected output: `[]`
Reasoning: every provider_id maps to exactly one hospital. The FD is satisfied.
