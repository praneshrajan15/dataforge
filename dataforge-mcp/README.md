# dataforge-mcp

`dataforge-mcp` exposes DataForge's shipped CSV profiling, detection, repair,
verification, and transaction-revert paths as Model Context Protocol tools.
This server supports DataForge's goal of advancing autonomous tabular repair
by letting an agent propose a cell correction, inspect the verification result,
and check which changes the installed writer actually applied.
[Product decisions](https://github.com/praneshrajan15/Dataforge/blob/main/PRODUCT.md#product-decisions)

```bash
python -m pip install dataforge_07_mcp
dataforge-mcp serve --allowed-root /path/to/csv/workspace
```

## Version and release status

- **Checkout source version:** `0.1.4` (`dataforge-mcp/pyproject.toml`), requiring `dataforge_07>=0.1.5,<0.2` and `mcp>=1.30.0,<2`.
- **PyPI version:** `0.1.4` (published `2026-12-31`, workflow run `52986198168`; TestPyPI rehearsal `52985583629`, both with `registry_approval_smoke` verified against core `0.1.6`).
- **Audit continuity:** `0.1.3` (uploaded `2026-12-04`, run `47376476145`) is archived in `docs/evidence/pypi/dataforge_07_mcp-0.1.3-backfill.json`.
- **Checkout vs. historical `0.1.0`:** The **General server in this checkout** tools below describe this repository's source. The `0.1.0` notes immediately below and **Tools in the PyPI 0.1.0 server** apply strictly to the historical `0.1.0` release.

## Before enabling writes in 0.1.0

> **Historical release note:** These caveats apply only to the PyPI `0.1.0` distribution, not the current `0.1.4` release or earlier `0.1.3` / `0.1.2` releases.

Check the server environment with `python -m pip show dataforge_07_mcp dataforge_07`.
For the PyPI 0.1.0 server, leave `--enable-apply` off and
`DATAFORGE_MCP_ENABLE_APPLY` unset when reviewing a specific edit.
The server imports the MCP 1.x API. An ordinary 0.1.0 installation can resolve
MCP 2.x and fail to start. To inspect that release in a separate environment,
install `'dataforge_07_mcp==0.1.0' 'mcp>=1.27,<2'` together.

`dataforge_verify_fix` evaluates the supplied edit. Its acceptance does not
queue that edit. `dataforge_apply_repairs` accepts a path and mode and runs its
own detection. It can report `applied: false` even after verification accepted
an edit. To evaluate detector-driven writes, point a separate server at a
disposable copy and check the returned applied edits and the resulting CSV.
The combined `dataforge_verify_and_apply` tool described in the checkout is
absent from the [0.1.0 distribution](https://pypi.org/project/dataforge-07-mcp/0.1.0/).

For local development from this repository:

```bash
cd dataforge-mcp
python -m pip install -e ".[dev]"
dataforge-mcp serve --allowed-root ..
```

The default transport is stdio, which is what local desktop MCP clients expect.
For local Streamable HTTP experiments:

```bash
dataforge-mcp serve --transport streamable-http --host 127.0.0.1 --port 8000
```

In the general server, select `dry_run` explicitly for previews. To allow
their apply mode, configure an explicit allowed root and enable apply.
Review every client's tool permissions first. Even with apply disabled,
profiling can stage files, revert can restore data and both ranking and
agent repair can contact a model provider.

```bash
dataforge-mcp serve --allowed-root /path/to/csv/workspace --enable-apply
```

## Tools

### General server in this checkout

Inspect the live tool list and arguments before use. The optional approval
server below replaces this list.

- `dataforge_profile` can persist the entire issue payload when `stage_to_disk`
  is enabled. Summary mode and pagination limit the response size only.
  `dataforge_detect_errors` inspects without writing.
- `dataforge_review_rank` can send the full row to a model provider to
  score a flagged cell. The provider client uses the core `providers` extra.
  Read-only access does not imply offline processing.
- `dataforge_verify_fix` checks one candidate. `dataforge_apply_repairs`
  redetects its own candidates. Neither carries a checked edit into the other.
- `dataforge_verify_and_apply` evaluates supplied edits. Use `expected_old_value`
  and recheck record identity. An eligible subset can be written. In this
  checkout, preview candidates are in `preview_fixes`, actual writes in
  `applied_fixes`, and held or rejected edits in `suggested_fixes`. Older
  clients should tolerate the additional field. On older servers even a
  dry run can list candidates under `applied_fixes`. Require apply mode,
  `applied=true`, the transaction record and independent readback.
- `dataforge_agent_repair` generates proposals. The default policy is
  `hosted` and can transmit data during a preview. Avoid this tool for
  an offline review of supplied edits.
- `dataforge_revert` performs a separate journal recovery. Preserve later changes.

### Reconcile one authorized invoice export

Install the candidate core and MCP wheels from the same checkout for the
invoice tools in this section. Launch the local approval server with
`--invoice-authorization` pointing to an operator-owned contract under
`--approval-root`. The resulting
`dataforge_reconcile_csv` tool previews or commits reconciliations for that
contract. The client selects the mode from the tool arguments.
[Authorization and commands](../specs/SPEC_invoice_reconciliation.md)

### Verify a complete invoice report

Start the local stdio server with a private report contract and an allowed data
root that contains the staged and recipient CSVs.

```bash
dataforge-mcp serve --allowed-root /path/to/data --approval-root /path/to/operator-state --invoice-report-authorization /path/to/operator-state/report.json
```

Call `dataforge_verify_invoice_report` with `phase="staged"` to obtain the
stage token. After delivery, call it with `phase="delivered"` and pass that token
as `expected_stage_token`. The server checks the recipient path designated by
the operator. [Report authorization and delivery checks](../specs/SPEC_invoice_report.md)

### Execute an approved batch

Since 0.1.1, an operator can start a local stdio server that offers
only previously approved writes. Keep the approval directory outside the
client's allowed data roots and use the same directory when approving via
`dataforge approve-batch`.

```bash
dataforge-mcp serve --allowed-root /path/to/data --approval-root /path/to/operator-state
```

Call `dataforge_apply_approved_batch` with the CSV's `path` and the approved
`digest`. Read the file independently after apply. For undo, the operator uses
the core CLI with the same approval directory. Use a client that cannot write
files directly when relying on the operator's approval boundary.

### Tools in the PyPI 0.1.0 server

> **Historical (`0.1.0` only):** Retained for users inspecting the older PyPI `0.1.0` release; see **General server in this checkout** above for the `0.1.4` source tools.

The PyPI 0.1.0 server exposes these five tools. Use the MCP client's tool list
to identify the capabilities of the running server.

- `dataforge_profile(path: str)` - summarize CSV shape plus detected issues.
- `dataforge_detect_errors(path: str)` - return detected issues only.
- `dataforge_verify_fix(fix_spec: dict)` - run one candidate fix through stale
  value checks, safety, and verification.
- `dataforge_apply_repairs(path: str, mode: "dry_run" | "apply")` - propose
  verified repairs and optionally write a reversible transaction.
- `dataforge_revert(txn_id: str)` - restore a transaction's original bytes.

## Client Configuration

Use the same server command for Claude Desktop, Cursor, Windsurf, or any local
MCP client that supports stdio servers:

```json
{
  "mcpServers": {
    "dataforge": {
      "command": "dataforge-mcp",
      "args": ["serve", "--allowed-root", "/path/to/csv/workspace"]
    }
  }
}
```

If your client cannot resolve the console script, replace `command` with the
absolute path returned by your shell:

```bash
which dataforge-mcp
```

On Windows PowerShell:

```powershell
Get-Command dataforge-mcp
```

Before describing a build as agent-ready, run an MCP Inspector smoke check
against a fixture directory and confirm the profile, detect, verify, dry-run
apply, and disabled-apply paths:

```bash
npx @modelcontextprotocol/inspector dataforge-mcp serve --allowed-root /path/to/csv/workspace
```

## Safety Model

For general repairs, `--enable-apply` or `DATAFORGE_MCP_ENABLE_APPLY=1`
enables apply mode. Operator authorization is a separate requirement.
Never treat this switch or a tool annotation as an access control for all
effects. Limit client access to the required tools and workspace.
The approval server enforces a different contract and can execute previously
approved batches without the general apply switch.

Check the receipt, held edits and the saved result. For a journaled CSV
restore, keep the journal and snapshot. The current file must still match
the recorded post-state. Use the operator's batch undo path for exact
approvals. Hold retries and undo if a previous outcome is unresolved.

## Release

The package is intended to release independently from the nested
`dataforge-mcp/` source directory as the `dataforge_07_mcp` distribution. It is
published on PyPI/TestPyPI with Trusted Publishing evidence. Future release
workflows build on tags matching:

```text
dataforge-mcp-v*
```

The package depends on `dataforge_07` and the official Python `mcp` SDK; it does
not vendor DataForge or add MCP dependencies to the core package.

Publish and verify the compatible core release before publishing its MCP
companion. The invoice commands require core 0.1.5 or later. For candidate
testing, install both wheels from the same checkout to exercise the intended pair.
