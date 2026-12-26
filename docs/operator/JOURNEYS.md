# Journey proof record

This record is for a stranger who needs to resume the 26 December 2026 proof.
It states what was tried, what the far end showed, and what remains unproven.

## Command

From a matching checkout, with the core wheel installed:

```bash
python -I docs/operator/journeys.py
python -I docs/operator/journeys.py --plant skip-repair
```

The first command must exit 0 and print `"ok": true` only when an independent
reader saw each promised outcome. The second must exit 0 only when the
declared-repair journey fails because the write was skipped and every other
journey still passes. A successful planted run is the red check: the checker
saw the missing outcome.

## What ran

- Tip revision: `783775621ed7ea56c1a6d97a64306cd164e7857f`,
  [qualification 51900701430](https://github.com/praneshrajan15/dataforge/actions/runs/51900701430).
  Boundary jobs for CPython 3.11 and 3.12 succeeded, and restore compared
  `journeys.json` and `journeys-red.json` byte for byte.
- Independent re-read of those artifacts: every distribution and evidence hash
  matched `manifest.json`. Both Pythons reported the same journey outcomes.
  The support index in that archive marks `watch`, `quickstart`, and `bench`
  as qualified.
- Earlier successful runs: `5416074` [51898401856](https://github.com/praneshrajan15/dataforge/actions/runs/51898401856)
  and `aa88c3e` [51897025883](https://github.com/praneshrajan15/dataforge/actions/runs/51897025883).

## Far-end outcomes observed

| Journey | Reader saw |
| --- | --- |
| Declared repair | Last row `10,MA,boston`; nine other rows unchanged; revert restored `877b28d3…` |
| Unpremised preview | Bytes unchanged; `next_actions` = `needs_declared_premise`; exit 1 |
| Stale `verify-apply` | File unchanged |
| Exact batch | A=90, B=50, C=1000; undo restored original bytes |
| Quickstart disaster demo | 1 proven write, 3 intercepted corruptions, byte-identical revert |
| Watch | Profile and dry-run left the file unchanged; apply wrote `boston`; revert restored bytes |
| Bench | Cached dirty table unchanged; one record with status `ok` |
| Attestation | Delivered file accepted; original bytes rejected |
| Red check | `--plant skip-repair` made declared repair fail as required |

## What did not work

- First hosted journey run failed because the zero-write fixture never raised a
  detectable issue, so the checker could not see a named premise.
- Second run failed because `repair` without `--dry-run` or `--apply` prints a
  usage error and no JSON. The written preview path is `--dry-run`.
- `journeys.yml` cannot be dispatched until that workflow exists on `main`.
- A fresh PyPI install of published 0.1.6 was not re-walked with this new
  command. Qualification installed the candidate wheel built from this revision.

## Fresh reviewer

A reviewer with none of this session's context was given only the operator
README, this record, and `journeys.py`. DataForge was not installed on the
laptop, so the reviewer could not run the command. The reviewer found that this
record and the README had described the red check as a nonzero exit, while the
script exits 0 when the planted repair correctly fails. That wording is now
corrected. The reviewer also noted that the written command prints JSON rather
than leaving the temporary CSV files for the person to open.

## Still unproven

- Windows
- Live disaster recovery and independent human operation
- `calibrate`, `measure-on-my-table`, and `release`
- MCP and dbt journeys beyond the existing installed approved-batch checks
- Invoice, dispatch, and reporting journeys beyond the qualification scripts
  already retained in the same archive
