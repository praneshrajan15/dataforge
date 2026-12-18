# SPEC: dataforge-mcp

> Status: Reviewed
> Owner: Praneshrajan15
> Guidance and capability metadata reviewed 16 December 2026

## 1. Purpose

Expose DataForge's shipped CSV profiling, detection, repair, verification, and
revert behavior through a local Model Context Protocol server. The server is a
standalone package so Claude Desktop, Cursor, Windsurf, and other MCP clients
can call DataForge without parsing terminal UI.

## 2. Server contracts

Discover tools and parameters from the running edition. The original five-tool
distribution differs from the [checkout](../dataforge-mcp/README.md#tools).
The general server exposes the capabilities below. Describe the most
consequential permitted call, including optional arguments.

| Tool | Observable effect |
| --- | --- |
| `dataforge_profile` | Reads CSV. With staging it writes the full issue payload even for a summary. |
| `dataforge_detect_errors` | Inspect detected issues. |
| `dataforge_review_rank` | Rank cells without changing the CSV. Can send entire rows to a model provider. |
| `dataforge_verify_fix` | Checks a proposed cell without scheduling a write. |
| `dataforge_apply_repairs` | Detects its own changes and can commit them. |
| `dataforge_verify_and_apply` | Evaluates supplied proposals and can commit a subset. |
| `dataforge_agent_repair` | Generates proposals and can write. Hosted policy is the default and may send data during dry runs. |
| `dataforge_revert` | Recovers a journaled transaction separately from apply mode. |

The approval server replaces the general tools with
`dataforge_apply_approved_batch` for the operator's CSV digest and path.
Optional contracts enable [invoice reconciliation](SPEC_invoice_reconciliation.md)
or [report readback](SPEC_invoice_report.md). One tool's approval grants
no authority to use a different path.

### External proposal receipts

For `dataforge_verify_and_apply`, project `applied_fixes` from the engine's
recorded writes. A dry run has none. Return eligible dry-run edits separately
in the additive MCP field `preview_fixes`. It is empty in apply mode. Held
and rejected edits remain in `suggested_fixes`. The count of eligible edits
can be positive on a preview. Verify the requested keys independently.
Older servers may omit the preview field and mislabel candidates as applied.
Treat any dry run as a preview regardless of the list or count.

## 3. Client-visible effects

Follow the [MCP annotation meanings](https://modelcontextprotocol.io/specification/2025-11-25/schema#toolannotations).
Mark tools that can replace data or a staged file as writable and potentially
destructive. An available undo operation does not make an overwrite additive.
Agent repair and ranking can interact with an external provider. Repeating a completed
approved batch with the same digest cannot reapply it. An unresolved state
must be reconciled before retry or undo. Annotations are hints. Enforce actual
permissions independently.

## 4. Constraints

- Keep stdio as the default. Restrict invoice tools to local stdio with
  explicit allowed roots and a separate operator-controlled approval directory.
- Select dry run explicitly for previews. General apply requires
  `--enable-apply` or `DATAFORGE_MCP_ENABLE_APPLY=1`. This governs neither
  provider access nor staging, journal recovery or exact approvals.
- Keep schema and CSV paths under configured allowed roots. Use the shared
  safety and verification path for repair proposals. Preserve the distinct
  operator contract for exact batches. Confirm results through readback.
- Preserve compatibility with the dependencies in the [package metadata](../dataforge-mcp/pyproject.toml).

## 5. Prior decisions

- `dataforge-mcp/` is nested in this repository but builds the standalone
  `dataforge_07_mcp` distribution.
- The package depends on `dataforge` and `mcp`; it does not vendor
  DataForge.
- Tool outputs are typed Pydantic models rather than Rich CLI text.

## 6. Integration

Exercise the server through stdio. Check advertised tool names, parameters
and annotations against observed effects in disposable fixtures. Keep core
and MCP candidate packages from the same revision.

## 7. Verification

- [Tool tests](../dataforge-mcp/tests/test_tools.py) cover eligibility,
  refusal, application, receipt verification and recovery.
- [Capability tests](../dataforge-mcp/tests/test_mcp_tools_mece.py) cover
  tool sets, side effects and the separation of server modes.
- [Stdio integration](../dataforge-mcp/tests/test_server_integration.py)
  checks the client-visible tool list and observes staged output.
- [Agent examples](../tests/unit/test_agent_geo_surface.py) exercise the
  documented proposal and preview with current and stale values.

## 8. Acceptance cases

### Case A.1. A detected decimal shift

The fixture can expose an outlier while the writer withholds the proposed
change. Preserve the source during preview and check the actual disposition.

### Case A.2. Apply and revert

Use a fixture with an eligible edit under a declared dependency. Verify
the observed write, keep the transaction and compare restored bytes. Hold
recovery if an intervening edit changed the post-state.

### Case A.3: Apply disabled by default
Input: `dataforge_apply_repairs(path, "apply")` without apply enablement.
Expected output: structured tool error explaining that apply must be explicitly enabled.
Reasoning: prevents an MCP host from accidentally granting mutation capability.

### Case A.4: Path outside allowed roots
Input: a CSV path outside the configured root set.
Expected output: tool rejects the path before reading or writing.
Reasoning: keeps local MCP access scoped to the user's chosen workspace.
