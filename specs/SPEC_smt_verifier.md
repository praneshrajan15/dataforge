# SPEC: SMT Verifier

> Status: Draft (aligned to current 0.1.6 code)
> Owner: @pranesh
> Last updated: 2027-01-02

Command qualification status is [docs/operator/support.json](../docs/operator/support.json).
A verifier `ACCEPT` is not write authority. Writes still require a declared
premise, safety allow, detector eligibility, and an explicit apply.

## 1. Purpose (2 sentences)

The SMT verifier validates candidate repairs against schema constraints before
they are applied. On the authoritative-schema path it runs with an independent
`DirectVerifier`; a fix is accepted only when both implementations accept.

## 2. Outcomes (measurable, binary pass/fail)

- [x] `SchemaToSMT` maps supported schema types to Z3 sorts (`Int`, `Real`, `String`).
- [x] Domain bounds are encoded as tracked constraints.
- [x] Functional dependencies are encoded as a finite conjunction of implications over the candidate's determinant group, not a `ForAll` over an unbounded integer and not a Python O(n^2) pair loop as the solver encoding.
- [x] `verify_fix()` / `SMTVerifier.verify()` returns `ACCEPT`, `REJECT`, or `UNKNOWN`.
- [x] `REJECT` includes a non-empty unsat core and a user-facing explanation that uses schema column names.
- [x] `UNKNOWN` is returned on timeout or unsupported type combinations.
- [x] Differential verification is fail-closed: `ACCEPT` only when SMT and Direct both accept; disagreement or `UNKNOWN` becomes `REJECT` on the apply path.
- [x] Unrelated pre-existing violations do not reject an otherwise-valid candidate (candidate-local reasoning).

## 3. Scope

**IN**:
- Canonical schema models in `dataforge.verifier.schema`
- Z3 compilation for candidate-fix verification against current table state
- Domain bounds, accepted values, regex, not-null, unique, primary key, and FD constraints that the verifiers actually encode
- Scoped encoding: only rows a constraint's verdict can depend on
- `DirectVerifier` as the z3-free diverse checker
- `differential_verify` combining both fail-closed
- Unsat-core explanation using schema-facing names
- Adjustable solver budget via `DATAFORGE_SMT_TIMEOUT_MS` (default 200 ms)

**OUT**:
- Automatic schema inference as write authority
- Repair synthesis inside the SMT layer
- Multi-fix global optimization across the entire issue list
- Treating `relationships` or `aggregate_dependencies` as verifier-enforced write authority (neither verifier loads the referenced relation or checks a cross-row aggregate)
- Schema-less advisory inferred guards as a substitute for the differential pair

## 4. Constraints

- Compatibility: Python 3.11 / 3.12, local CPU only.
- Backward compatibility: `SMTVerifier` remains importable from `dataforge.verifier`.
- Safety invariant: a qualified CSV repair or `verify-apply` fix is not applied unless verification returns `ACCEPT`. On the authoritative-schema path that means both independent checkers accept.
- Compare Z3 mathematical reals against floating-point values in the representation the receiver consumes. Preserve identifier spelling and leading zeros.

## 5. Prior decisions (locked — require new spec to change)

- The verifier is bound to a concrete working table, not schema-only reasoning.
- FD reasoning is candidate-local: unrelated pre-existing violations do not reject an otherwise-valid candidate.
- Z3 is the selected SMT solver. `DirectVerifier` is the independently written diverse checker and imports no z3.
- Unsat-core explanations must mention schema column names, never raw Z3 variable names.
- FD encoding expands the finite determinant group into implications. The earlier unbounded `ForAll` left the decidable fragment and produced timeout `UNKNOWN`s.
- Default-on for the authoritative path via `RepairPipelineRequest.require_independent_agreement`.

## 6. Task breakdown (atomic sub-tasks)

### 6.1 Canonical schema types
- Acceptance: `Schema`, `FunctionalDependency`, `DomainBound`, `AcceptedValues`, `RegexConstraint`, `RelationshipConstraint`, and `AggregateDependency` construct and validate.
- Depends on: none

### 6.2 Z3 sort compilation
- Acceptance: supported types compile, unsupported types return `UNKNOWN`.
- Depends on: 6.1

### 6.3 Domain-bound verification
- Acceptance: below-min and above-max candidate values reject with tracked labels.
- Depends on: 6.2

### 6.4 Functional-dependency verification
- Acceptance: a candidate that would violate an FD relative to its affected row/group rejects with an FD unsat core.
- Depends on: 6.2

### 6.5 Direct verifier and differential combination
- Acceptance: `DirectVerifier` evaluates the same spec without z3; `differential_verify` accepts only when both accept.
- Depends on: 6.3, 6.4

### 6.6 Explanation
- Acceptance: unsat-core text uses schema names.
- Depends on: 6.3, 6.4

## 7. Verification

- Unit tests: `tests/unit/test_smt_verifier.py`, `tests/unit/test_smt_timeout_reporting.py`
- Direct / differential tests live beside the verifier package
- Integration tests: repair pipeline tests that require independent agreement
- Equivalence: Hypothesis suite asserting SMT and Direct agree over random schemas/tables/fixes

## 8. Acceptance gate (ALL must be TRUE to mark SPEC complete)

- [x] All Section 2 outcomes are met.
- [x] All Section 6 tasks have "passes".
- [x] No test in `tests/regression/` fails.
- [x] `DECISIONS.md` records the Z3 choice.
- [x] Verifier explanations do not expose internal Z3 symbol names.

## Appendix A — Toy cases (write the FIRST failing tests from these)

### Case A.1: Decimal-shift fix within bounds
Input:
```python
df = pd.DataFrame({"amount": ["100", "105", "98", "1020", "103"]})
schema = Schema(columns={"amount": "float"}, domain_bounds=(DomainBound(column="amount", min_value=0.0, max_value=5000.0),))
fix = ProposedFix(
    fix=CellFix(row=3, column="amount", old_value="1020", new_value="102", detector_id="decimal_shift"),
    reason="10x too large",
    confidence=0.9,
    provenance="deterministic",
)
```
Expected output: `ACCEPT` from the verifier when the candidate is inside bounds.
Reasoning: valid numeric repair inside bounds should pass verification. Detector write authority is a separate gate: `decimal_shift` is not in `CONSTRAINT_CHECKABLE_DETECTORS`, so this ACCEPT still does not auto-apply.

### Case A.2: Domain-bound rejection
Input: same shape, but candidate value `-5` against `min_value=0`.
Expected output: `REJECT` with a domain-bound unsat core.
Reasoning: tracked domain labels must explain why the fix is unsafe.

### Case A.3: FD rejection on dependent change
Input: schema contains `code -> name` and `name -> state`; candidate changes `name` so it disagrees with the `state` group it enters.
Expected output: `REJECT`
Reasoning: local FD reasoning must catch downstream consistency violations caused by a single fix.

### Case A.4: Unsupported type yields unknown
Input: schema contains a column type unsupported by the encoder.
Expected output: `UNKNOWN`
Reasoning: fail conservatively when the solver encoding is incomplete. Differential combination must not turn that `UNKNOWN` into `ACCEPT`.
