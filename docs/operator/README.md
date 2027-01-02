# Operate an offline installation

Use [the support index](support.json) with the **Installed safety qualification** run for the exact source revision. A qualified row requires both installed Python jobs and the restore job to pass. An incomplete run leaves that revision unqualified. [Core 0.1.6](https://pypi.org/project/dataforge-07/0.1.6/) is published. Other distributions retain their own release status and contracts.

To check an integrated revision, open [Installed safety qualification](https://github.com/praneshrajan15/dataforge/actions/workflows/qualification.yml), select the automatic run for the target commit or choose **Run workflow** on `main`. Confirm the run's full commit ID before using the results. This workflow has read-only repository permissions and no deployment step. Record the workflow URL and save both qualification archives before they expire after seven days. Each archive includes `out/manifest.json`, the distribution hashes, test reports, signed history and observed results.

## 3 a.m. Recovery Card (READ-DO)

> [!CAUTION]
> **STOP — KILLER ITEMS.**
> - **NEVER delete a pending marker** to force a retry.
> - **NEVER auto-retry** an interrupted, `unresolved`, `diverged`, or `stopped` write.
> - **NEVER discard later edits** made after the recorded transaction.
> - **Quarantine the export** whenever observed bytes differ from expectations.

### Preconditions

1. Stop all writers targeting the file or database.
2. Preserve the target, `.dataforge/`, `.evidence-state/`, grants, and approval root intact.
3. Gather saved `txn_id` (from apply output or `.dataforge/` journal files), `digest` (from approval records / `.evidence-state/approved-batches/`), `head`, and original source digests.
4. Confirm authority and policy scope in [support.json](support.json) and [SECURITY.md](../../SECURITY.md).

### Choose exactly one recovery path

| Path | Inspect (read-only) | Revert (authorized, unchanged post-state only) |
| --- | --- | --- |
| **1. Journaled `repair` / `verify-apply`** | `dataforge audit <txn-id> --recovery --json` (add `--search-root <dir>` if needed) | `dataforge revert <txn-id> --json` (add `--search-root <dir>` if needed) |
| **2. Exact approved batch (CSV)** | `dataforge batch-status <digest> --state-root <private-dir>` (CSV only; no DuckDB status CLI yet) | `dataforge undo-batch <digest> --state-root <private-dir>` (CSV or DuckDB) |
| **3. Dispatch `evidence` (experimental; also `investigate`)** | `dataforge evidence status <target> <txn-id>` (`investigate verify <target> <grant> <sources>` replays) | `dataforge evidence undo <target> <txn-id> <head>` |
| **4. Hosted Azure Playground (stateless dry-run)** | Check `/health` and revision list in [DEPLOY.md](../../playground/web/DEPLOY.md) | Roll back Container App revision per [DEPLOY.md](../../playground/web/DEPLOY.md) |

*(Release parity note: `dataforge-07-mcp` `0.1.4` is published on PyPI (run `52986198168`; TestPyPI `52985583629`) and recorded in [publish_report.json](../evidence/pypi/publish_report.json); `0.1.3` audit continuity is archived in [dataforge_07_mcp-0.1.3-backfill.json](../evidence/pypi/dataforge_07_mcp-0.1.3-backfill.json).)*

### Post-check and hold criteria

1. On path 1, exit `2` from `--recovery` means pending, unconfirmed, or invalid/missing log; hold.
2. On path 1, exit `1` means legacy v1 journal; verify bytes independently.
3. On path 2, `unresolved` or `held` requires steward reconciliation; leave `.dataforge/locks` intact and never force.
4. On path 3, `target`, `txn_id`, `head` are positional args; no `--` flags.
5. On path 3, `investigate` has no `undo` command; use `evidence undo`.
6. Reopen the file or relation independently; compare against retained original SHA-256.
7. For security incidents or credential exposure, follow [SECURITY.md](../../SECURITY.md).

## Investigate partial dispatch evidence

Install the `standing` extra on a disposable hosted Ubuntu 24.04 runner
with Python 3.11 or 3.12. Use the matching core 0.1.6 wheel in a fresh
environment. The new route and enrollment options require this version. The [example](investigation.py) creates signed synthetic
materials, uses the installed CLI and checks the CSV from a separate reader.

```bash
python -I docs/operator/investigation.py
```

A stale roster says trip 01 belongs in B. The current page for its route
is unavailable. The first inspection spends one tick, holds trip 01 and
establishes D for trip 02. The next edition supplies C for 01 and E for
02. The fill grant cannot amend D. Substituting a new grant after the
inspection is refused. A fresh edition explicitly permits both changes.
The example protects a later outside edit, then checks both reversals
after that editor withdraws the change.

For your own **synthetic** test, follow the [version 2 contract](../../specs/SPEC_dispatch_evidence.md#partial-evidence-under-a-version-2-grant).
Keep the source directory and the clock under steward control. Supply
absolute paths. The first command can spend the allowance even if a page
is missing. The second reconstructs the same plan without a new request.

```bash
dataforge investigate collect "$target" "$grant" "$sources"
dataforge investigate verify "$target" "$grant" "$sources"
```

Save the sealed plan, `investigation_head` and original inputs independently.
Inspect `search.steps`, `replies` and each key under `decisions`. An unread
partition can leave a row open. Other rows can still be ready. Use the exact
verified `digest` when the plan has authorized changes.

```bash
dataforge investigate apply "$target" "$grant" "$sources" "$digest"
```

**Apply can replace the CSV.** Under standing permission, `investigate run`
combines collection and application. The Python equivalents are `collect`,
`replay`, `apply` and `process` in `dataforge.evidence.inquiry`. Verify the
reader, keep the transaction ID and head and follow the status and undo
instructions below. If a request or write is interrupted, preserve the full
installation and reconcile the attempt before continuing. Never delete a
reservation or reissue an uncertain write to obtain a fresh allowance.

With the next valid grant, `dataforge investigate profile "$target" "$grant"`
returns reusable structural preferences from the active receipt chain.
Supply its saved JSON with `--profile` to collect or run. A short or
contradictory history can yield no rules. Check the profile's origin and
withdraw stale copies. It conveys no permissions or business answers.

### Carry experience to a fresh export

The [installed example](investigation.py) includes two synthetic deliveries.
On Monday the three proposed assignments yield no current decisions. On
Tuesday the same allowance opens a map and the register it identifies. Read
the protected serial numbers and the assigned bays from the saved file.
A later correction switches the office. The example tests a refused duplicate,
an intervening withdrawal of write rights and undo in reverse order.

Use an unused version 2 grant and the [enrollment contract](../../specs/SPEC_dispatch_evidence.md#standing-enrollment).
The steward prepares one private policy, its empty ledger and the signed
materials. Issue a new event, target binding and allowance for each delivery.
The CLI reconstructs eligible observations automatically. No exported profile
is required. Keep a matching prior receipt and head when correcting a file.

```bash
dataforge investigate collect "$target" "$grant" "$sources" --routes
dataforge investigate verify "$target" "$grant" "$sources"
dataforge investigate apply "$target" "$grant" "$sources" "$digest"
```

For a delegated write under the same authority, use
`dataforge investigate run "$target" "$grant" "$sources" --routes`.
A sealed edition cannot be retried with a different planner. Compare
`search.routes.episodes`, the step's `reason.without_learning`, the paid
requests and the actual CSV. A higher forecast can still lead to fewer repairs.
Use the default by omitting `--routes` on a new grant. Keep the enrollment
if you still want to enforce its ceilings and track event identity.
`--routes` is optional and experimental. It does not change write authority,
and this source revision makes no claim that it beats a maintained native
workflow.

To try a separate practice profile, fit it from authorized synthetic comparisons
and add `--profile "$rules"` alongside `--routes`. Use a new output path.
The installed example meters those practice copies through the same CLI.
Synthetic action counts do not establish labor minutes. Recurring human effort
remains unmeasured.

```bash
dataforge investigate fit-routes "$comparisons" > "$rules"
```

Pause the workflow before changing the policy. Disable `learn` to suppress
automatic use of enrolled observations. Set `inspect` to false to suspend
new inquiries and pending writes. Keep the ledger, original grants, signed
sources, clocks and local evidence directories. Use the current transaction
and head for separately authorized recovery. An interrupted, inconsistent or
full ledger needs steward reconciliation before further work.

### Learn across complete investigations

For an explicit test of the experimental chain learner, the same
[installed example](investigation.py) completes three separately
authorized repairs on different fields. The first page in a chain
can be decisive even if it settles nothing alone. The example exports
a preference to another installation, changes which evidence is useful
and checks the CSV after a helpful and a harmful transfer. It also
checks that undo removes local learning eligibility.

To inspect the pattern from an active receipt chain, supply the **next**
valid grant for that installation. Keep the result in a new private file.
Use a separate fresh investigation for the receiving synthetic export.

```bash
dataforge investigate profile "$target" "$grant" --chains
dataforge investigate collect "$other" "$other_grant" "$other_sources" --chains --profile "$rules"
dataforge investigate verify "$other" "$other_grant" "$other_sources"
```

Here `rules` points to the saved first result. Omit `--profile` to use only
local learning. Review `search.chains` and `search.chain_review` alongside
the actual attempts. Verification spends no additional allowance.
A grant can be consumed even when the investigation makes no changes.
A version 1 page profile cannot be used as a version 2 chain profile.
Neither supplies proof or permission to act. If the origin is uncertain
or the source has changed, withhold the profile. See the
[forecast limits](../../specs/SPEC_dispatch_evidence.md#optional-whole-chain-forecasts).

### Compare two final requests

Install the core wheel with the `standing` extra. Use this experimental option
only for synthetic dispatch data. The existing planner remains the default.

A steward can supply a private JSON array of reviewed comparisons. Each entry
gives the extra verified rows over stopping after the same requests. For example,
`{"lookup": 2, "measured": 0}` means the lookup settled two more rows and the
measurement settled none. Record an incomplete comparison as `null`.

Use separate authorized practice copies with the same visible evidence, service
conditions, time and budget. Charge both requests and check both exports and
their recovery. Keep the receipts separately. The fit command takes summary
counts on trust and cannot tell whether the copies were matched. An ordinary
receipt for a single choice cannot establish the other outcome.

```bash
dataforge investigate fit-pairs "$comparisons" > "$rules"
dataforge investigate collect "$target" "$grant" "$sources" --pairs --profile "$rules"
dataforge investigate verify "$target" "$grant" "$sources"
```

Use absolute paths in an isolated directory. Check that fitting succeeded and
inspect the rules before collection. The version 3 file contains preferences,
so keep it private and withdraw it if the underlying practice is invalidated.
Use a new output file each time. The receiving grant must still be unused.
You can also pass both flags to `investigate run` under standing authority.

Compare the `baseline` and chosen page in the recorded step, then check which
rows the recipient can verify. A change in ordering may help, do nothing or
harm coverage. A late reply cannot refill a sealed allowance. Keep the receipt
and use the same apply, status, hold and recovery instructions as above.
See the [advice contract](../../specs/SPEC_dispatch_evidence.md#paired-final-requests)
and [installed example](investigation.py).

## Dispatch evidence v1

Use this experimental path only on synthetic files in an isolated, steward-controlled
directory. Install the exact candidate wheel with its `standing` extra. From the
matching checkout on the hosted runner, run the complete example.

```bash
python -I docs/operator/evidence.py
```

The dispatch sheet has a missing bay on trip 01. The roster says B. An open
appeals register leaves that assignment uncertain. The example checks two
possible decisions for the same trip. One confirms the blank. The other authorizes
B. A later edition changes B to C. The script reads back both changes, refuses
undo while someone else's serial-number edit is present and restores the
original bytes after the editor withdraws that edit. Expect `before` to be
`hold`, `alternatives` to contain `preserve` and `repair`, and `restored` to be true.

The [version 1 contract](../../specs/SPEC_dispatch_evidence.md) defines the
signed documents, limits and trust assumptions. Keep the grant and evidence
outside reader control. Use absolute paths. For one authorized edition the
Python entry point is `dataforge.evidence.process(target, grant, sources)` with
three `Path` arguments. The corresponding CLI invocation is below.

```bash
dataforge evidence run "$target" "$grant" "$sources"
```

**This command can write.** Inspect every entry in `plan.decisions` even
when the batch reports `applied`. A held row may share a file with confirmed
changes. Check `citations` against `documents` and the original material.
Use `inquiries` to find missing evidence. Preserve the original JSON and
the command result in a private directory. Keep `txn_id` and `head` independently.

For a separate preview, use these commands in place of `run`. Set `preview`
to a fresh private file. Supply the exact `digest` from the verified plan on
apply. The digest binds the preview. Only the current steward grant allows a write.

```bash
dataforge evidence plan "$target" "$grant" "$sources" > "$preview"
dataforge evidence verify "$target" "$grant" "$sources" "$preview"
dataforge evidence apply "$target" "$grant" "$sources" "$digest"
dataforge evidence status "$target" "$txn_id"
```

Check `observed_sha256` against the intended result, compare the receipt
head to the saved head and reopen the CSV by its business key. For authorized
recovery of the latest confirmed change use the saved identifiers.

```bash
dataforge evidence undo "$target" "$txn_id" "$head"
```

A `diverged`, `stopped` or `unresolved` status requires inspection. After
interruption keep the CSV, `.dataforge`, `.evidence-state`, grants and signed
editions together. The JSON filenames in `.evidence-state/approved-batches`
contain batch IDs. A pending write can already be visible to a reader. Quarantine
the export and reconcile before retrying. A matching current digest alone cannot
confirm success. Keep all later edits. Never delete a pending marker to retry.

In a qualification artifact, `out/dispatch-inputs.json` holds the signed synthetic
materials. The separate `out/evidence.json` records the pin and reader digests.
Restore uses the verified archive, original signed inputs and a new disposable
path. It compares both JSON files byte for byte. A local receipt hash needs a
trusted retained copy. It carries no issuer signature.

## Deciding whether a blank needs repair

Run `dataforge repair export.csv --dry-run --json` on the authorized snapshot. A review-only result returns status 1 when there are no eligible fixes. Read `receipt.suggested_fixes`, `failure_reasons` and `applied_fixes` separately. A `plausibility_only` value with reason `inferred_fd_not_declared` describes what other records suggest. Its confidence field is zero because no probability has been calibrated. An exception or an intentionally empty field can look identical to a missing value. Keep the value empty until that distinction is settled.

Check the stated grouping with the data steward. Does a site always have a required zone for this export, or can it change by period, transfer or waiver? Declare only a rule that actually governs every affected record. For example, in a synthetic extract where the steward has confirmed that each site requires its single recorded zone, a schema may contain the following dependency.

```yaml
columns:
  site: string
  zone: string
functional_dependencies:
  - determinant: [site]
    dependent: zone
```

Use `--schema` to preview again. Check the source digest, donors, protected values and exact patch before authorizing `--apply`. A reviewed discovery alone supplies no default authority. Missing keys, conflicts and absent witnesses require further evidence. Never replace possible codes such as `NA` based on the vote of neighboring rows. A blank derived from a declared rule still depends on the accuracy of that declaration and its witnesses. At least one supporting row must retain the same key and value after the proposed edits. If another edit moves the last donor out of the group, the fill is withheld. Inspect the remaining edits separately. If the owner cannot resolve the scope, retain the original.

In each qualification archive, `out/blank.json` and `out/transfer.json` compare suggestions and actual effects against synthetic business cases. The same input may have two possible interpretations. Count those as alternative scenarios. `out/replay.json`, `out/transfer_replay.json` and `out/numeric_replay.json` repeat earlier draws. `out/numeric.json` tests measurements and codes under varying units. `out/authority.json` tracks authorized changes and independent readback through recovery. Restore reuses the saved seed and compares all seven records byte for byte.

## One repair from start to finish

The data steward owns the premise. This synthetic file describes a single approved city per state. That premise would be inappropriate for a general address book. In this fixture nine rows say `boston` and the last says `bostonn`. The authority for repair comes from the declared functional dependency and the operator's decision to apply it.

In the hosted Ubuntu 24.04 qualification job, with the exact core wheel installed in the active isolated environment, run the following from the checked-out revision. Keep project execution on the authorized hosted runner.

```bash
python -I docs/operator/walkthrough.py
```

The script creates a disposable directory, previews, checks the unchanged bytes, applies the declared repair and reopens the CSV with a separate reader. Expect row 10 to contain `10,MA,boston`, nine unchanged rows and identical original and recovered SHA-256 values. It inspects both the journal and pending state before reverting. No credentials, hosted models or network are required by the exercise.

To walk every installed journey this revision claims to operate, including a declared repair, a refused unpremised write, a successful `verify-apply`, an interrupted write, an exact batch, `quickstart`, `watch`, `bench` and attestation, run:

From the repository root, with the matching core wheel installed:

```bash
python -I docs/operator/journeys.py
```

Expect exit 0 and a JSON report whose `ok` field is true only when an independent reader saw each promised outcome. The same run also writes the observed CSV or relation rows under the report's `observe_dir` when `--observe-dir` is set. A command that exits 0 without changing or preserving those bytes is a failure. To confirm each checker can go red, run `python -I docs/operator/journeys.py --plant-all`. That command exits 0 only when each planted fault makes its own journey fail and every other journey still passes. `--plant skip-repair` remains the single declared-repair red check. If a planted run still reports success, the checker cannot see a missing outcome. `calibrate`, `measure-on-my-table`, and `release` remain deferred in the support index and are not part of this command. MCP and dbt journeys run only when those consoles are installed. The same command is the Windows journey check on a hosted Windows runner.

For the complete check use [the workflow](../../.github/workflows/qualification.yml). It acquires dependencies and operating system tools before network isolation. It builds six distributions, including the core wheel from its source archive. A separate hosted machine installs the saved wheels, rechecks the signed incident and compares the observed outcomes. A wheel hash identifies its bytes. A version number alone cannot identify this build.

## Authorize exactly one kind of effect

| Operator | Before writing | Verify and recover |
|---|---|---|
| Data steward | Preview `repair` or `verify-apply` with `--dry-run`. Supply declared premises, an explicit apply request and any required confirmations. Use unique keys or zero-based rows. When the schema declares `primary_key_columns`, name each `verify-apply` record with those keys; row index remains the physical address. | Inspect applied and held edits separately. Reopen the file, verify the attestation against that copy and retain the journal and snapshot. Use `revert` only against the recorded result. |
| Approval owner | Review every cell, absolute target, old value and digest with `approve-batch`. Use a separate private state root. | Execute the recorded digest with `apply-batch`. Check all fields. Use `batch-status` for CSV and `undo-batch` for exact batches. Keep later edits intact. |
| Warehouse operator | Pin the DuckDB file, schema, relation and key. Use `dataforge-dbt apply-batch` with the reviewed profile. | Reopen the relation and verify rows by key including protected rows. Use the same state root for operator undo. Never restore the whole database over unrelated work. |
| MCP operator | Use a dedicated stdio session with explicit `--allowed-root` and separate `--approval-root`. Keep approvals, snapshots and data directories operator-controlled. | Expose only `dataforge_apply_approved_batch` for the exact workflow. Stop the server before changing roots or permissions. Verify receipt independently. Perform recovery through the operator CLI. |
| Invoice controller | Pin supplier, edition, amount basis, source digest, target and revision in the local authorization. Preview `reconcile-csv` and require the previewed target digest on apply. | Verify staged and delivered files separately with `verify-invoice-report`. Missing recipient evidence holds delivery. Restart optional MCP invoice sessions after contract changes. |

Keep exclusive control of the workspace. DataForge coordinates cooperating writers with a path lock. It cannot exclude third-party writers that ignore this lock or a hostile administrator. Keep secrets, journals, approvals and snapshots outside reader access. A journal hash chain detects changes against a trusted head. It does not authenticate the issuer. CSV repairs preserve logical fields and column order. Quoting and line endings may change. Revert restores the original bytes. JSONL, NDJSON and Parquet are inspection-only on this file repair path.

## When a write stops

1. Stop writers. Preserve the target and its entire adjacent `.dataforge` directory plus the private approval directory. Keep the original paths, permissions and digests. Never delete a pending marker to enable a retry.
2. Use `dataforge audit <txn-id> --recovery --json` from the target directory. For a CSV batch use `dataforge batch-status <digest> --state-root <private-directory>`. For experimental dispatch `evidence`, use `dataforge evidence status <target> <txn-id>` and `dataforge evidence undo <target> <txn-id> <head>`. Inspect the recorded phase and observed file separately.
3. An unconfirmed, missing, divergent or unreadable state needs explicit reconciliation. Even a match to the intended digest leaves an interrupted operation unconfirmed. A verified ordinary journal alone cannot lift a hold. A legacy v1 journal remains unverified even when byte-checked recovery succeeds.
4. Have the data steward compare the preserved original, intended fields, independent reader copy, later edits and current authority. Record the disposition and supporting digests. If the result cannot be established, keep the target quarantined. Where reconstruction is authorized, create a separately reviewed copy from a verified source, preserve all intervening edits, issue fresh authority and verify the new reader before switching. Retain the interrupted tree intact. No automated reset or inferred approval is provided.

## Recurring reports

The reporting controller uses the isolated synthetic installation only. The [incident driver](../../scripts/ci/qualification/incident.sh) requires the disposable PostgreSQL and Calc environment created by the workflow. The worker proposes from authorized snapshots. Only the recipient may promote a certified edition. Use `dataforge report autonomous understand <workspace> discover` for a proposal and `follow --once` for a single worker response. Inspect `rules`, `explain` and `changes` with the review principal. Their standalone counterparts use the `reporting-engine v2-*` commands.

Check recipient, period, publication identity, predecessor, due time, authority and every business key. March group membership changes from A 0 and B 1 to A 1 and B 0, with total 1. March local and February stay unchanged. A withdrawal reopens dependent work. Preserve earlier signed receipts. Verify CSV, the recalculated workbook and the SQL reader after each correction. If permission expires or the evidence changes, stop and obtain a fresh authorized snapshot. Escalate opposing feasible answers with the missing distinction. Correct an earlier delivery through a separately authorized linked edition. Never execute a business decision from a reassessment.

## Installation limits

The [dependency notes](dependencies.md) describe the isolated compiler exception and the scope of the checks. General MCP, provider calls, warehouse credentials, dbt rebuilds, deployment and remote publication are outside this procedure. The hosted replay demonstrates synthetic restoration. Live disaster recovery and independent human operation remain untested.
