# Journey proof record

This record is for a stranger who needs to resume the 26 December 2026 proof.
It states what was tried, what the far end showed, and what remains unproven.

## Command

From the repository root of a matching checkout, with the core wheel installed:

```bash
python -I docs/operator/journeys.py
python -I docs/operator/journeys.py --plant skip-repair
python -I docs/operator/journeys.py --plant-all
```

The first command must exit 0 and print `"ok": true` only when an independent
reader saw each promised outcome. Pass `--observe-dir` to keep the CSV or
relation rows a person can open. The planted commands must exit 0 only when
each named journey fails and every other journey still passes.

MCP and dbt journeys run only when those consoles are installed. Qualification
runs them with `--with-mcp` and `--with-dbt`. `--plant-all` includes
`mcp-escape` only when the MCP console is present.

Installed safety qualification also installs published `dataforge-07==0.1.6`
and runs the core command. The Installed journeys workflow runs the same
command on Ubuntu 24.04 and Windows 2025.

## What ran

- Merge revision on `main`: `76735e46b615a2fb72631752b5c02eb7d4342aa9`,
  [qualification 51906830723](https://github.com/praneshrajan15/dataforge/actions/runs/51906830723).
  Boundary, published, and restore jobs succeeded. Independent rehash of both
  archives matched `manifest.json`.
- Extended journey revision: `ac3a72e203096267b74c3162fafaaae6d326d668`,
  [qualification 51910403494](https://github.com/praneshrajan15/dataforge/actions/runs/51910403494)
  and [journeys 51910407408](https://github.com/praneshrajan15/dataforge/actions/runs/51910407408).
  Boundary 3.11 and 3.12, published 0.1.6, restore, Ubuntu candidate, and
  Windows candidate all succeeded.
- Earlier extended run: `3442b00`
  [qualification 51909066139](https://github.com/praneshrajan15/dataforge/actions/runs/51909066139).
- Independent re-read of those artifacts: every distribution and evidence hash
  matched `manifest.json`. Ubuntu, Windows, and published 0.1.6 reported the
  same core journey outcomes. Observed declared-repair files ended with
  `10,MA,boston`.

## Far-end outcomes observed

| Journey | Reader saw |
| --- | --- |
| Declared repair | Last row `10,MA,boston`; nine other rows unchanged; revert restored `877b28d3…` |
| Unpremised preview | Bytes unchanged; `next_actions` = `needs_declared_premise`; exit 1 |
| `verify-apply` | Stale proposal left the file unchanged; eligible apply wrote `1,15`; revert restored bytes |
| Interrupted write | Recovery audit named `unconfirmed` / `diverged`; later edit `04,90` remained |
| Exact batch | A=90, B=50, C=1000; undo restored original bytes |
| MCP batch | Path outside the allowed root held; approved cells landed; undo restored bytes |
| dbt batch | Reopened relation showed A=90, B=50, C=1000; undo restored original rows |
| Quickstart disaster demo | 1 proven write, 3 intercepted corruptions, byte-identical revert |
| Watch | Profile and dry-run left the file unchanged; apply wrote `boston`; revert restored bytes |
| Bench | Cached dirty table unchanged; one record with status `ok` |
| Attestation | Delivered file accepted; original bytes rejected |
| Windows | Same core outcomes as Ubuntu, including the planted red checks |
| Published 0.1.6 | Same core outcomes as the candidate wheel |
| Red checks | `skip-repair`, `stale-apply`, `skip-undo`, `clobber-recovery`, and `mcp-escape` each made only their own journey fail |

## What did not work

- First hosted journey run failed because the zero-write fixture never raised a
  detectable issue, so the checker could not see a named premise.
- Second run failed because `repair` without `--dry-run` or `--apply` prints a
  usage error and no JSON. The written preview path is `--dry-run`.
- The first extended run failed because `verify-apply --json --dry-run` exits 1
  when nothing was written. The checker now accepts that exit when the file is
  unchanged.
- An automatic qualification job on Windows failed the workflow checker, which
  requires Ubuntu 24.04. Windows journeys now run only on the dispatch-only
  journeys workflow.
- `journeys.yml` could not be dispatched until that workflow existed on `main`.

## Fresh reviewer

A reviewer with none of this session's context was given only the operator
README, this record, and `journeys.py`. The reviewer found that the README did
not say to run from the repository root or that success means exit 0; that
three planted faults always raised instead of failing a reader check; and that
`--plant-all` omits `mcp-escape` when MCP is absent. Those points are corrected
here. The reviewer also noted that a wheel alone does not contain
`journeys.py`, and that observed files are kept only with `--observe-dir`.

## Still unproven

- Live disaster recovery and independent human operation
- `calibrate`, `measure-on-my-table`, and `release`
- Re-qualify any later commit that only updates this record before treating
  the support index as current for that commit
