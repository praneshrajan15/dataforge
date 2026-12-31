# Detectors

Detectors are pure pandas-based scanners that emit typed `Issue` records. Each
issue includes row, column, issue type, severity, confidence, reason, and an
optional expected value.

## Shipped detector families

Twelve issue families ship. **Detection and write authority are separate**: only two detectors may
auto-apply, and only from a declared functional dependency. Named explicitly on one line, because a
detector that gains write authority silently is worse than one that loses it noisily:
`fd_violation` and `missing_value` may auto-apply, and no other family may.
The rest surface issues for review and their repairs are calibration-bound. "May auto-apply" below
means membership of
`CONSTRAINT_CHECKABLE_DETECTORS`, which
[dataforge/domain/vocabulary.py](https://github.com/praneshrajan15/dataforge/blob/main/dataforge/domain/vocabulary.py)
treats as an allowlist a detector must earn with a committed measurement.

The count is the size of the closed `IssueTypeLiteral` vocabulary and is checked against it by
`scripts/ci/readme_truth.py`, so a new family cannot ship undocumented. Eleven families come from the
eleven detectors in the default ensemble — one id each, since `time_format_cruft` was split out of
`format_violation` on 2026-09-01 — and `semantic_domain_violation` is the twelfth, opt-in.

The split was a write-safety fix, not tidying. The two detectors had shared the `format_violation`
id while putting incompatible things in `Issue.expected`: `format_violation` a shape **mask**
(`9999-99-99`), `time_format_cruft` a substitutable **value** (`6:55 a.m.`). Because `Issue` carries
no detector identity apart from its issue type, nothing downstream could tell them apart, and the
review-suggestion path guards only on `expected is None` — which a mask satisfies. Splitting the ids
is what let the value be surfaced as a suggestion without the mask being surfaced with it.

<!-- GEN:DETECTORS:START -->
| Detector | Finds | May auto-apply | Repair, when permitted |
| --- | --- | --- | --- |
| `type_mismatch` | Values that do not match the dominant column type | no | Would blank a sentinel in a numeric column; removed from the allowlist 2026-08-25 after 156 flags and zero proposals across three corpora |
| `decimal_shift` | Numeric values that appear off by powers of ten | no | Removed on measurement: precision 0.0000 on three datasets, 263,428 false rewrites on an error-free table |
| `fd_violation` | Functional dependency conflicts from schema metadata | **yes**, declared FD only | Align the dependent value when a strict majority exists |
| `missing_value` | Empty or sentinel cells in a populated column | **yes**, declared FD only | Fill from a unanimous determinant group |
| `format_violation` | Values whose shape departs from the column's dominant shape | no | Detection-only, and now on measurement: its repairer produced 10,356 writes, repaired 0 real errors and corrupted 10,356 clean cells across four corpora |
| `categorical_normalization` | Case and spacing variants of one category | no | Detection-only. Its repairer passes both removal criteria yet stays withheld: 38% of its writes are harmful, because a majority vote over the column's own values tracks the corpus's corruption rate rather than the truth |
| `outlier` | Numeric values far from the column's distribution | no | Detection-only |
| `duplicate_row` | Repeated rows | no | Detection-only |
| `date_transposition` | Dates whose day and month appear swapped | no | Detection-only |
| `entity_consensus` | Cells that disagree with other rows describing the same entity | no | Detection-only |
| `semantic_domain_violation` | Values outside an externally learned column domain | no | Detection-only, and structurally so: no repairer exists, so it has no write path on any surface. Opt-in -- construct the detector explicitly with a fetched, hash-verified constraint artifact |
| `time_format_cruft` | Time strings carrying formatting cruft around a substitutable time value | no | Detection-only / review suggestion carrying a substitutable value rather than a shape mask; split out of `format_violation` on 2026-09-01 |
<!-- GEN:DETECTORS:END -->

## Write-authority constraint kinds

<!-- GEN:AUTHORITY:START -->
Derived from `dataforge/domain/vocabulary.py`:

| Constraint kind | Confers write authority | Tier | Summary |
| --- | --- | --- | --- |
| `accepted_values` | **yes** | strong | Closed allowed value set per column |
| `columns` | **yes** | strong | Conditional on declared type being in `DISCRIMINATING_COLUMN_TYPES` |
| `domain_bounds` | **yes** | strong | Numeric min/max range constraint per column |
| `functional_dependencies` | **yes** | strong | Determinant-to-dependent functional dependency |
| `primary_key_columns` | **yes** | strong | Declared primary key column (inert alone on the 14-attack corpus) |
| `regex_constraints` | **yes** | strong | Regular-expression value constraint per column |
| `not_null_columns` | **yes** | weak | Non-empty check only (weak: 9/14 discriminable attacks admitted alone) |
| `unique_columns` | **yes** | weak | Distinctness check only (weak: 10/14 discriminable attacks admitted alone) |
| `aggregate_dependencies` | no | unenforceable | A cross-row aggregate cannot be checked by either verifier, both of which reason about one candidate value against the rows it can see. |
| `pii_columns` | no | unenforceable | A policy marker, not a value predicate: it says a column is sensitive, never what its values may be. |
| `relationships` | no | unenforceable | Referential integrity requires the REFERENCED relation, and no verifier loads it: neither SMTVerifier nor DirectVerifier contains a relationship branch. |

Declared column types conferring authority (`DISCRIMINATING_COLUMN_TYPES`): `decimal`, `float`, `int`, `integer`, `real`. All other spellings (including `str`, `string`, `date`, `datetime`, `bool`, and unknown names) confer no write authority.
<!-- GEN:AUTHORITY:END -->

Per-detector write measurements, including the clean cells each would overwrite, are in
`docs/trust/bypass-allowlist-evidence.md` and, for the two withheld repairers, in
`docs/trust/withheld-repairer-result.md`. Three of the families in this table carry no committed
write measurement because they have never proposed a write; that is an absence of evidence, not
evidence of safety.

## Contract

Detectors do not mutate data. Repairers consume detector output and may propose
fixes, but the write path remains gated by safety, SMT verification, and the
transaction journal.
