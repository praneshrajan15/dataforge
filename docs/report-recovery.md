# Operating the report recovery reference

This development service works on an isolated, versioned CSV and a dedicated PostgreSQL subscriber. The two [sample histories](../tests/reports/cases/README.md) are constructed from published values. The publishers have no connection to this implementation. Keep customer data and production credentials out of the examples.

Choose the authority you want to grant. A [single edition](#authorize-one-edition) pins one proposed change. A [recurring feed](#follow-recurring-releases) lets an approved publisher supply new facts under a fixed contract. Both start in shadow mode. They use separate runner folders.

## Inspect a proposed repair

In an isolated development environment, install the project with its `reports` extra. Run the following from the repository root. None of these commands contacts a provider, writes a report or activates a grant.

```sh
python -m pip install '.[reports]'
dataforge report discover tests/reports/cases/weekly --history
dataforge report simulate tests/reports/cases/weekly
dataforge report simulate tests/reports/cases/families
dataforge report forecast tests/reports/cases/forecast
dataforge report investigate tests/reports/cases/weekly
```

The weekly simulation shows six edits. The input changes of 1,000 and 2,000 raise the September 12 four-week mean from 203,250 to 204,000. Using only the larger change would leave 250 uncorrected. The family simulation changes one cell and lists all protected keys. The forecast reads only the rounded observation and hypothetical corrections. It returns the range of adjustments preserving every compatible result, the unresolved scenarios and the partitions created by individual questions.

The [hosted workflow](../.github/workflows/report-recovery.yml) exercises the installed runner, PostgreSQL, the native SQL alternative, the service, the console and both container builds. Ordinary CI uses an ephemeral database, simulated storage and token issuers, and mocked model responses. It requires no Azure credentials. A separately enabled [live check](../tests/reports/live_blob.py) uses a temporary Azure identity for an isolated, versioned container and disposable PostgreSQL. The package build also checks that the runner can simulate an amendment without a network or writable input mount.

## Establish meaning and authority

A report folder contains a frozen `issued.csv`, a reviewed `contract.json` and a separate `source.csv` of authorized observations. Each CSV has the columns `series,period,value`. Dates use ISO calendar dates. The (series, period) key must be unique. Values are canonical integers, with negative inputs allowed for signed adjustments. Each input has limits of 10,000 rows and 8 MiB. These limits do not imply a measured latency guarantee.

A [contract](../dataforge/reports/contract.py) binds the feed, issuer, method, edition, complete issued roster, protected cells and change ceiling. Each editable cell names its source, operation, width, interval in days, rational scale, rounding rule and display unit. An omitted rule protects the cell. Every source key must be accounted for. Confirm business meaning, correction scope, archive access, service identities and permissions separately. Check that supplied zero adjustments correspond to real coverage.

With `--history`, discovery reads [prior transitions and allowed calculations](../tests/reports/cases/weekly/history.json). It requires at least two distinct earlier transitions. Historical inputs and revised outputs must use the same method. Repeated inputs, conflicting rosters or a target transition in training stop the search. Several rules fitting the observations leave an unresolved mapping. A draft has no authority. Inspect, amend and save the confirmed contract in the report folder. Independently verify the current period and issuer against the original release.

## Plan for loss of evidence

1. Use `forecast` before requesting any retained information. Reuse an existing result or an authorized, complete recomputation where available. The forecast ranks single-threshold questions by the smallest total priority settled across the two possible answers. It assumes no probability distribution.
2. Define [watch.json](../dataforge/reports/watch.py) locally. Bind the disclosure group, exact expected dates, source series, rounded window, candidate changes, allowed threshold, minimum number of compatible sums per answer, source loss time, full action budget, retention deadline and issuer's Ed25519 public key. Group all overlapping disclosures together. `dataforge report readiness FOLDER` previews the deadline, both partition sizes and the policy fingerprint without reading source rows.
3. An authorized issuer must sign the exact bytes returned by `Watch.message(observations_csv_bytes)`. Store the raw 64-byte signature in `observations.sig`. Use a protected, existing absolute directory for `DATAFORGE_WATCH_LEDGER` and an independent local secret of at least 32 random bytes encoded in hex for `DATAFORGE_WATCH_KEY`.
4. Run `dataforge report readiness FOLDER --confirm FINGERPRINT` before the last safe start. The command checks the signature, date roster and mean and can save one authenticated answer. A second policy for the same group fails. Keep the ledger available across restarts. A new folder, reset ledger, external information or overlapping groups assigned different names can defeat the disclosure limit. The minimum counts compatible sums, not people. This is not a general privacy guarantee.
5. A later approved `revision.json` can supply the watch policy fingerprint and a complete list of signed adjustments relative to the original mean. Omit `source.csv` in this mode. The contract may contain one exact replacement from the watched source for the last period. Other cells must be protected. A revision requires agreement across every surviving sum. It cannot ask another question. The grant must expire by the retention deadline. See the [post-expiry integration test](../tests/reports/test_watch.py).

The runner never takes ownership of deleting the original publisher data. Authorized cleanup of raw inputs, backups, logs and archived copies remains a deployment responsibility. The watch replaces an expired answer with a tombstone when evaluated. Enforce deletion separately at the deadline even when polling is stopped.

## Connect a disposable subscriber

Provision two distinct least-privilege logins named `report_import` and `report_reader` in a dedicated PostgreSQL database. A migration owner applies [receiver.sql](../dataforge/reports/receiver.sql) once. The reader needs only the ordinary view. The importer stages complete snapshots through COPY and changes the active pointer in the transaction that records the version and operation. Seed the initial edition from the approved storage version with `Receiver.promote(Release(feed, version, operation, None, issued_bytes))`. Confirm its contents with a separate reader.

Use a private, version-enabled, non-hierarchical Azure block blob with an unencoded CSV. Bind a **dedicated untagged** blob and restrict tag modification independently. [Azure tag changes do not advance the ETag](https://learn.microsoft.com/en-us/rest/api/storageservices/set-blob-tags). An ETag check alone cannot exclude a concurrent tag change. Preserve earlier versions under the owner's retention policy. Verify authorization for version reads, tag inspection and conditional publication on that exact object.

Provide `DATAFORGE_IMPORT_DSN` and `DATAFORGE_READ_DSN` through local secret injection with TLS certificate and host verification. Keep the entire folder private to the runner. Use one durable location per feed and secure its backups.

## Follow recurring releases

### Configure the publisher

On each authorized upstream release, the publisher writes the period's original `issued.csv`, a **complete** snapshot of `source.csv`, then [release.json](../dataforge/reports/issuer.py). An adjustment is cumulative from the original edition. For example, replacing an adjustment of 2,000 with 3,000 adds another 1,000 to the last delivery. Never use the corrected CSV as that period's new baseline.

```json
{
  "stream": "<fresh stream UUID>",
  "issuer": "eta",
  "feed": "weekly",
  "basis": "sa-and-nsa",
  "period": "2026-09-12",
  "observed": "<actual observation timestamp with UTC offset>",
  "base_version": "<immutable publisher Blob version ID>",
  "base_sha256": "<lowercase SHA-256 of issued.csv bytes>",
  "facts_sha256": "<lowercase SHA-256 of source.csv bytes>"
}
```

Use a dedicated publisher job with no subscriber credentials. Inject an absolute `DATAFORGE_ISSUER_KEY_FILE` path to a protected 32-byte raw Ed25519 seed outside the input and exchange directories. Alternatively, integrate the Python `issue` function with a signing callback. Pin the corresponding public key independently on the runner.

```sh
dataforge report issue /publisher/snapshot --outbox /publisher/exchange
```

Run this hook from the existing release process. It checks both hashes and atomically updates a signed `latest.dfr` in the existing exchange directory. Repeating an identical snapshot returns its existing digest. Keep that file between runs for sequencing. Mount the **directory** read-only on the runner, with permissions to read the replacement file. Restrict writes to one issuer. The packet contains source facts in clear text. Protect it accordingly. The [signature](https://www.rfc-editor.org/rfc/rfc8032.html) authenticates the issuer's assertion. Verify the issuer's actual source coverage independently.

### Configure the runner

Put the reviewed [weekly template](../tests/reports/cases/weekly/contract.json) and a [recurring.json](../dataforge/reports/series.py) like the following in a fresh runner folder. Replace the placeholders and review the illustrative limits. Omit `binding.json`. The example assumes the first publisher version and seeded consumer match the template exactly.

```json
{
  "version": 1,
  "stream": "<same stream UUID>",
  "public_key": "<32-byte Ed25519 public key in lowercase hex>",
  "inbox": "/runner/exchange",
  "account": "storageaccount",
  "container": "releases",
  "name": "latest.csv",
  "client_id": "<storage managed identity client UUID>",
  "first_version": "<first publisher Blob version ID>",
  "first_period": "2026-09-12",
  "interval": "days",
  "stride": 7,
  "rolling": ["sa", "mean4", "nsa"],
  "expires": "<approved expiry timestamp with UTC offset>",
  "max_age_seconds": 691200,
  "max_releases": 52,
  "max_superseded": 0,
  "total_edits": 312,
  "max_delta": {"sa": 4000, "mean4": 1500, "nsa": 3000},
  "allow_recovery": false,
  "share_progress": false
}
```

The calendar advances only the listed series. Each new period needs its own publisher version and the next expected date. Revisions to one period reuse its original version. Every signed observation consumes a sequence number, including unchanged snapshots. A duplicated poll consumes nothing. The template limits edits per revision. The mandate also bounds total edited cells and each series' maximum change from **both** the original and the previous delivery.

Default to consecutive sequence numbers. A positive `max_superseded` allows up to 32 omitted intermediate snapshots only within the same period, with an authenticated link to the processed packet and the same baseline. Skipped numbers still count toward the release limit. No gap can skip a reporting period or the first packet. When `inbox` is absent, use a customer-controlled atomic transfer to `latest.dfr` in the runner folder. Pick exactly one input location.

### Preview and activate once

```sh
dataforge report simulate /runner/weekly
dataforge report connect /runner/weekly
dataforge report activate /runner/weekly --confirm "$REVIEWED_IDENTITY"
dataforge report follow /runner/weekly --interval 30
```

Recurring simulation reads both destinations without creating runner state. Review the feed, window dependencies, exact edits and scope. Confirm the identity printed by `connect` only after verifying the issuer, rules, authorization and destinations. The identity binds both configuration files and connection settings. Changing these requires a new review. Keep the runner's `.runner` directory on a single trusted, durable volume. A copied or rolled-back ledger can defeat cumulative limits.

Use `follow --once` with a scheduler or supervise the long-running process. Standalone operation checks the local grant on every cycle. With a coordinator, the runner polls for a lease and respects the service cadence. Inspect local results with `dataforge report inspect /runner/weekly` and reopen the publisher and consumer with `dataforge report verify /runner/weekly`.

| Observation | What to expect |
|---|---|
| The new publisher version is correct and the subscriber still serves the prior verified report | Import that exact version and check the consumer. The CSV remains unchanged. |
| The report needs correction | Stage and verify a minimal diff. Publish conditionally, import and check the complete consumer before advancing the checkpoint. |
| An acknowledgement is lost | Reconcile durable evidence on retry. If a newer packet has arrived, a completed repair requires matching transaction records, version, bytes, committed import and reader result. An unexplained intermediate state holds. |
| A source is stale, a key changes, a limit is exhausted or a competing version appears | Investigate. Preserve the original packets and runner history under the agreed retention policy. Never reset the ledger to clear a hold. |

For a separately permitted recovery, use `dataforge report recover /runner/weekly --confirm <latest.packet>` with the full packet digest from `inspect`. This applies only to the latest uncontested repair when both destinations shared its predecessor. A repeat confirmation rechecks the restored head. Recovery consumes no additional edit allowance and never refunds changes. If recovering should halt later releases, stop the scheduler first and disconnect afterward. Use `dataforge report disconnect /runner/weekly` to disable further work locally. It preserves recovery evidence.

A later observation may propose a value that recovery removed from a specific key. DataForge holds that change, even when it would arrive through a subscriber-only import in a later window. Inspect `withdrawn` in the local simulation and determine why the value has returned. If it is now correct, run `dataforge report allow-reinstatement /runner/weekly --confirm "$REVIEW_DIGEST"` using the simulation's `review` digest. This records an exception for that packet. The next poll still checks all other limits. Different values can proceed autonomously. Keep authorized local transaction snapshots for the duration of the grant.

The [calendar replay](../tests/reports/test_year.py) uses synthetic weekly releases, independent SQL and full PostgreSQL readback. [Crash tests](../tests/reports/test_crash.py) interrupt real processes at transaction boundaries. Both use simulated object storage. The separate [issuer test](../tests/reports/test_issuer.py) exercises the signed handoff without a manual file copy.

### Operate through interruptions

**Check what the evidence covers.** Delivery verification compares the entire PostgreSQL view with the result calculated from the authorized facts. A valid signature and complete key set can still encode a missed revision as zero. Simulation distinguishes authentication from independent source completeness. If the latter is required, establish that control before allowing publication.

**Rotate PostgreSQL passwords.** Before enrollment, configure each connection with a stable host, database, login, TLS settings and an explicit [passfile](https://www.postgresql.org/docs/16/libpq-pgpass.html) path. Use a separate private file for each role, mode 0600 on Linux. Keep passwords out of the DSNs. Protect the directory and atomically replace each file on rotation. Verify fresh logins and rejection of the old credentials. See the [SCRAM rehearsal](../tests/reports/rotate_credentials.py). Changing a connection string changes the identity of the grant.

**Detect a stale runner.** For a fresh recurring enrollment, a database owner can install [checkpoint.sql](../dataforge/reports/checkpoint.sql) after the subscriber schema. Set `witness_checkpoints` to true in the mandate before connecting. This authorizes the subscriber to retain the stream ID, sequence of checkpoint digests and timestamps. It adds no report values to that log. Use a direct PostgreSQL connection with session-level advisory locks. Protect the subscriber independently of runner backups. A disconnected or inaccessible witness prevents advancement. Offline `inspect` only describes the local state.

When enabled, the runner stages its next local checkpoint, appends its digest to PostgreSQL and installs the local copy. This also covers unchanged releases and recovery. If the database committed before the local installation, stop the scheduler and use `dataforge report reconcile-checkpoint FOLDER`. It can install only the staged checkpoint matching the latest subscriber digest. Verify both destinations before restarting. If the required local file is gone, recover the matching authorized backup and investigate. Never clear the database history or change stream identity to force progress. This check cannot recover a lost disk, prevent a privileged rewrite or detect a simultaneous rollback of both stores.

**Understand the commit boundary.** The importer limits lock waits and rechecks the current Blob and authority after staging, just before database commit. A failed check rolls back the database transaction. A published Blob may still need reconciliation. Pausing cannot recall a commit already in flight. On an interrupted import followed by newer evidence, identical subscriber values alone do not identify which operation committed.

## Authorize one edition

`binding.json` has this shape, with placeholders that must be replaced before connection.

```json
{
  "account": "storageaccount",
  "container": "releases",
  "name": "latest.csv",
  "client_id": "<local storage managed identity client UUID>",
  "cumulative_edits": 6,
  "permit": {
    "policy": "<reviewed simulate policy SHA-256>",
    "issued": "<original CSV SHA-256>",
    "source": "<approved observations SHA-256>",
    "predecessor": "<exact Azure version ID>",
    "expires": "<time with zone>",
    "amend": true,
    "recover": true
  }
}
```

For a published CSV with a stale subscriber, set both write and recovery flags to false and include `import_version` and `import_digest` for the exact approved successor. The import-only path cannot call Blob replacement.

| Command under `dataforge report` | Effect |
|---|---|
| `connect FOLDER` | Compare predecessor and reader, display the local enrollment fingerprint, reserved edits and additional cost. |
| `activate FOLDER --confirm FINGERPRINT` | Reserve changes and authorize only these inputs, settings and connections. |
| `run FOLDER` | Execute or resume a standalone grant. A coordinated grant needs a lease through `poll`. |
| `inspect FOLDER` | Read the local journal and current activation status. |
| `verify FOLDER` | Reopen both surfaces and compare identity, bytes and complete consumer values. |
| `recover FOLDER --confirm FINGERPRINT` | Restore a previously delivered, uncontested edition with a distinct version and verify it. |
| `disconnect FOLDER` | Remove local enrollment and activation flags. Retain the journal, budget and recovery material. |

The local cumulative limit defaults to the contract's maximum edits. Activation reserves the entire change once, including across interrupted imports. Recovery never refunds it. Resuming after disconnection requires reconnecting and explicitly activating the same reviewed operation. A new edition needs a fresh reviewed policy. Never erase state to retry, unblock capacity or override a conflict. The journal needs separate storage protection against deletion and rollback.

A publication conflict requires investigation. Acknowledge delivery only after reader verification. For one subsequent independent edit, [compensate](../dataforge/reports/compensate.py) can prepare a new inverse contract using the exact authorized successor. The steward must confirm why its changes are independent and separately approve the new operation. Overlapping dependencies, changed populations and unidentified versions hold.

## Optional investigation

Without both a local model profile and `DATAFORGE_REPORT_MODEL_KEY`, investigation uses deterministic observations only. Select an approved profile with `--approved-model PATH`. [Endpoint](../dataforge/reports/investigate.py) accepts a full HTTPS URL without a query, model, adapter kind, per-thousand-token prices, call budget in USD and tool allowlist. Use a compatible chat completions endpoint, Azure deployment with a compatible endpoint, or Anthropic Messages. Only fixed Boolean observations can enter the prompt. The model cannot supply code or authorize changes. Provider usage and pricing are estimates. Enforce hard limits at the provider. The parallel review experiment splits the same six calls and cost allowance and is disabled in the CLI.

## Coordinate one invited tenant

The service uses its own database and login. A migration owner provisions `report_control` and applies [coordination.sql](../services/reports/coordination.sql). Only the service receives `REPORT_CONTROL_DSN`. Use `REPORT_TENANT`, `REPORT_BROWSER` and `REPORT_AUDIENCE` for tenant, SPA and API application IDs. Configure v2 tokens, the delegated `Reports.Access` scope and the SPA popup callback at `/auth.html`. Assign human application roles `Report.Admin`, `Report.Steward`, `Report.Editor` or `Report.Observer`. Use an app-only `Report.Runner` role with the `idtyp` claim. The API validates the tenant, subject, client, audience, issuer and roles using the [Entra claims model](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation).

For an existing deployment of the original reference schema, pause work and have the migration owner apply [upgrade-follow.sql](../services/reports/upgrade-follow.sql) once. Fresh installations use only the current coordination schema.

Add a local `coordinator` object with `scope` (fresh UUID), `origin` (HTTPS origin only), `audience` (API UUID) and `client` (runner identity client UUID). An administrator pairs that scope with the runner's object and client IDs and a non-sensitive alias. Start paused. Configure the customer scheduler to run `dataforge report poll FOLDER` or supervise `follow` for recurring grants. Each poll claims at most one job.

Scheduled jobs default to verification only. For a recurring grant, enable **Follow signed releases** during enrollment and select a cadence between 60 and 86,400 seconds. Each due poll can reconcile a release once the runner is locally active. The service cannot activate it. The cadence is a minimum delay between completion and the next automatic job. Pausing cancels pending work and prevents lease renewal. A write already sent can finish. Inspect the actual destinations before resuming. A steward can revoke a binding. Stop the scheduler and disconnect locally during removal.

By default the runner returns the request identity, lease and a limited result code. Setting `share_progress` to true locally also shares the verified sequence, pending flag, remaining edits and releases, and evidence validity deadline. This enables the console to distinguish repeat checks of the same result and flag expiry. Leave it off when those facts could reveal sensitive business activity.

Use the [Azure runbook](../playground/web/DEPLOY.md) for subscription selection, rollout and revision rollback. Keep the reporting deployment in a separate resource group. Explicit approval and a cost review are required before creating billable resources. Template compilation alone does not establish connectivity or service readiness.

1. Review the [network template](../services/reports/infra/network.bicep) with the network owner. Supply a non-overlapping private /23. It creates distinct delegated subnets for the [Container Apps workload profile](https://learn.microsoft.com/en-us/azure/container-apps/custom-virtual-networks) and PostgreSQL, a [linked private DNS zone](https://learn.microsoft.com/en-us/azure/postgresql/network/concepts-networking-private) and a service identity without role assignments.
2. Supply the database subnet and DNS zone outputs to the [database template](../services/reports/infra/database.bicep). Use a secure parameter source for the administrator credential. Apply the migration through an approved private connection. Store only the restricted login in the service secret. Configure the diagnostic destination, budget and alerts. Test restore in isolation.
3. Grant the new service identity scoped registry pull and secret read rights. Supply the environment and identity outputs, approved immutable image digest and versioned Key Vault secret URL to the [service template](../services/reports/infra/service.bicep). Check the commit at `/healthz` and database access at `/readyz`. Verify Entra sign-in, runner enrollment, pause and readback on disposable data before approving any operation.

## Qualification still required

The [isolated Azure run](https://github.com/praneshrajan15/dataforge/actions/runs/49221291916) used federated CI authentication, real block blobs and a disposable PostgreSQL subscriber. It exercised both sample reports, byte restoration, version readback, a conditional write conflict and refusal of tagged blobs. It did not use a hosted production coordinator or a deployed runner's managed identity. Trusted image signing, unattended evidence cleanup, disaster recovery, end-to-end latency under realistic workloads, customer usability and comparative advantage remain open. Require independent review of every live grant, integration and incident procedure before invitation. A service rollback restores application code. A report recovery is a separate action with its own authority and readback.
