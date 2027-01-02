# Apply preserves untouched CSV bytes, including CRLF line endings

**Status**: closed. The 2026-08-26 finding below is retained as the original measurement.
Qualified CSV repair now uses the same field-preserving patch as invoice and evidence writes.

## What is measured now

Applying a **one-cell** repair to a CRLF-delimited CSV changes only that cell's bytes.

On `dataforge/fixtures/premised_fd_10rows.csv` — 11 lines, one provable `fd_violation` on row 10:

| Quantity | Before apply | After apply |
| --- | --- | --- |
| CRLF terminators | 11 | 11 |
| LF terminators | 0 | 0 |
| File size (bytes) | 147 | 146 |
| Bytes removed | — | 1 |
| Lines re-terminated | — | 0 |
| Cells changed | — | 1 |

The remaining byte is the repaired token `bostonn` → `boston`. Revert still restores the
snapshot, including the original CRLF terminators.

An **LF** source has **0** lines re-terminated by the same repair.

Reproduce with:

```
python scripts/bench/measure_line_ending_rewrite.py --artifact eval/results/line_ending_rewrite.json
```

The script normalises the fixture to each dialect before measuring, so the developer's git
`autocrlf` setting cannot decide the result.

Reproduced by `tests/integration/test_concurrent_apply.py::TestQualifiedRepairPreservesUntouchedBytes`
and `TestApplyPreservesCrlfLineEndings`.

## Original finding, recorded 2026-08-26

Found while replacing a concurrency claim that had been prose for weeks with tests that assert
outcomes. The first race test failed on this, not on the race.

Applying a **one-cell** repair to a CRLF-delimited CSV rewrote **every line ending in the file**.
On the same 11-line fixture, 11 CRLF terminators became 0, the file shrank from 147 bytes to 135,
and 11 lines were re-terminated to change 1 cell. The cause was that the apply path re-serialised
the table rather than patching bytes in place, and the serialiser wrote `\n` regardless of the
input dialect.

That rewrite was reversible: revert restored byte identity from the snapshot, and the journal
audited `verified`. It was a reviewability defect. A reviewer asking "what did DataForge change?"
on a CRLF file saw every line modified.

The 2026-08-26 session declined to change the write path in the same commit as the concurrency
tests, because the serialised form was consumed by the snapshot, the post-apply hash, the patch
plan, and the warehouse dry-run contract. The close condition named then was either recording the
source dialect or patching the changed cell in place. This page now records the second of those.

## What this does NOT say

- It does not widen write authority. Invoice, evidence, and approved-batch authorization are
  unchanged.
- It does not make a repair correct. Detection, proof, and recovery remain separate checks.
- Historical 2026-08-26 figures describe the previous writer, not the current one.
