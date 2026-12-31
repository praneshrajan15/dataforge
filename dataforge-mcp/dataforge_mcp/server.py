"""Executable MCP server for DataForge."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from dataforge_mcp.tools import (
    _allowed_roots,
    _ensure_under_allowed_root,
    _resolve_csv_path,
    configure_mcp_security,
    dataforge_agent_repair,
    dataforge_apply_repairs,
    dataforge_detect_errors,
    dataforge_profile,
    dataforge_revert,
    dataforge_review_rank,
    dataforge_verify_and_apply,
    dataforge_verify_fix,
)

TransportLiteral = Literal["stdio", "streamable-http"]


_READ_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
# Describe the most capable invocation, even for tools that default to a preview.
# An undo path does not make an overwrite additive.
_WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)


def create_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    approval_root: Path | None = None,
    invoice_authorization: Path | None = None,
    invoice_report_authorization: Path | None = None,
) -> FastMCP:
    """Create a FastMCP server with all DataForge tools registered."""
    if invoice_authorization is not None and approval_root is None:
        raise ValueError("Invoice reconciliation requires an operator approval directory.")
    if invoice_report_authorization is not None and approval_root is None:
        raise ValueError("Invoice report verification requires an operator approval directory.")
    mcp = FastMCP(
        "DataForge",
        instructions=(
            "Use only the configured CSV approvals and operator contracts. "
            "Reconcile unresolved outcomes before further action."
            if approval_root is not None
            else "Check the source, intended value and operator authority separately. "
            "A single-cell check queues no change. Caller proposals may apply in part. "
            "Use a dedicated approval server for exact CSV batches. "
            "Ranking and hosted agent repair can send data externally even without writing."
        ),
        host=host,
        port=port,
        stateless_http=True,
        json_response=True,
    )
    if approval_root is not None:
        state_root = approval_root.resolve()
        if any(
            state_root.is_relative_to(root) or root.is_relative_to(state_root)
            for root in _allowed_roots()
        ):
            raise ValueError("The approval directory must be separate from allowed data roots.")

        @mcp.tool(
            name="dataforge_apply_approved_batch",
            description="Apply one locally approved CSV batch by digest without detecting new edits.",
            annotations=_WRITE_ANNOTATIONS.model_copy(update={"idempotentHint": True}),
        )
        def apply_approved_batch(path: str, digest: str) -> dict[str, str]:
            from dataforge.approved_batch import BatchOutcomeUnknownError, execute_approved_batch
            from dataforge.transactions.files import SourceLockError

            try:
                target = _resolve_csv_path(path)
                status = execute_approved_batch(
                    digest,
                    state_root=state_root,
                    check_target=True,
                    expected_target=target,
                )
            except BatchOutcomeUnknownError as exc:
                return {"status": "unresolved", "reason": str(exc), "digest": digest}
            except (OSError, ValueError, SourceLockError, csv.Error) as exc:
                return {"status": "held", "reason": str(exc), "digest": digest}
            return {"status": status, "digest": digest}

        if invoice_authorization is not None:
            import json

            from dataforge.cli.emit import invoice_repair_result
            from dataforge.invoice_reconciliation import (
                InvoiceSourceAuthorization,
                _unique_object,
                reconcile_invoice_csv,
            )

            raw_contract = json.loads(
                invoice_authorization.read_bytes(), object_pairs_hook=_unique_object
            )
            contract_version = (
                raw_contract.get("version") if isinstance(raw_contract, dict) else None
            )

            if contract_version == "invoice_evidence_v2":
                from dataforge.invoice_evidence import (
                    InvoiceEvidenceAuthorization,
                    reconcile_invoice_evidence,
                )

                v2_policy = InvoiceEvidenceAuthorization.load(
                    invoice_authorization, state_root=state_root
                )
                _resolve_csv_path(v2_policy.target)
                if v2_policy.release_mode == "row_scoped":
                    assert v2_policy.staged_output is not None and v2_policy.held_output is not None
                    _ensure_under_allowed_root(Path(v2_policy.staged_output))
                    _ensure_under_allowed_root(Path(v2_policy.held_output))

                @mcp.tool(
                    name="dataforge_reconcile_csv",
                    description="Reconcile the single CSV configured by the local operator (v2).",
                    annotations=_WRITE_ANNOTATIONS,
                )
                def reconcile_csv_v2(
                    mode: Literal["preview", "apply"] = "preview",
                    expected_target_sha256: str | None = None,
                ) -> dict[str, object]:
                    receipt = reconcile_invoice_evidence(
                        v2_policy,
                        state_root=state_root,
                        contract_path=invoice_authorization,
                        mode=mode,
                        expected_target_sha256=expected_target_sha256,
                    )
                    return receipt.model_dump(mode="json")

            else:
                policy = InvoiceSourceAuthorization.load(
                    invoice_authorization, state_root=state_root
                )
                _resolve_csv_path(policy.target)

                @mcp.tool(
                    name="dataforge_reconcile_csv",
                    description="Reconcile the single CSV configured by the local operator.",
                    annotations=_WRITE_ANNOTATIONS,
                )
                def reconcile_csv(
                    mode: Literal["preview", "apply"] = "preview",
                    expected_target_sha256: str | None = None,
                ) -> dict[str, object]:
                    receipt = reconcile_invoice_csv(
                        policy,
                        state_root=state_root,
                        contract_path=invoice_authorization,
                        mode=mode,
                        expected_target_sha256=expected_target_sha256,
                    )
                    return invoice_repair_result(receipt, policy)

        if invoice_report_authorization is not None:
            from dataforge.invoice_report import (
                InvoiceReportAuthorization,
                InvoiceReportReceipt,
                verify_invoice_report,
            )

            report_contract = invoice_report_authorization.absolute()

            def load_report_policy() -> InvoiceReportAuthorization:
                try:
                    policy = InvoiceReportAuthorization.load(report_contract, state_root=state_root)
                    for path in (policy.staged, policy.recipient):
                        _ensure_under_allowed_root(Path(path))
                except (OSError, RuntimeError) as exc:
                    raise ValueError(f"Could not load invoice report authorization. {exc}") from exc
                return policy

            load_report_policy()

            @mcp.tool(
                name="dataforge_verify_invoice_report",
                description="Verify the configured invoice report or read back its recipient copy.",
                annotations=_READ_ANNOTATIONS,
            )
            def verify_report(
                phase: Literal["staged", "delivered"] = "staged",
                expected_stage_token: str | None = None,
            ) -> dict[str, object]:
                try:
                    report_policy = load_report_policy()
                except ValueError:
                    return InvoiceReportReceipt(
                        status="unverified",
                        code="invalid_authorization",
                        reason="The report authorization is unavailable or uses disallowed paths.",
                    ).model_dump(mode="json")
                return verify_invoice_report(
                    report_policy,
                    state_root=state_root,
                    phase=phase,
                    expected_stage_token=expected_stage_token,
                ).model_dump(mode="json")

        return mcp

    mcp.tool(
        name="dataforge_profile",
        description=(
            "Profile a CSV and page issues. Setting stage_to_disk writes the full issue "
            "payload beside the CSV even with summary_only enabled."
        ),
        annotations=_WRITE_ANNOTATIONS,
    )(dataforge_profile)
    mcp.tool(
        name="dataforge_detect_errors",
        description=(
            "Read-only issue scan: return detected tabular anomalies with optional "
            "limit/offset pagination."
        ),
        annotations=_READ_ANNOTATIONS,
    )(dataforge_detect_errors)
    mcp.tool(
        name="dataforge_verify_fix",
        description=(
            "Check one CSV proposal against the current value and applicable rules. "
            "Without a schema the inferred guard is advisory. No edit is queued."
        ),
        annotations=_READ_ANNOTATIONS,
    )(dataforge_verify_fix)
    mcp.tool(
        name="dataforge_review_rank",
        description=(
            "Rank flagged cells without changing the CSV. Ranking can send entire rows "
            "to a model provider. Use only with permission for external processing."
        ),
        annotations=_READ_ANNOTATIONS.model_copy(update={"openWorldHint": True}),
    )(dataforge_review_rank)
    mcp.tool(
        name="dataforge_apply_repairs",
        description=(
            "Detect and propose new deterministic repairs. Apply mode can change the CSV. "
            "This does not execute a previously checked proposal."
        ),
        annotations=_WRITE_ANNOTATIONS,
    )(dataforge_apply_repairs)
    mcp.tool(
        name="dataforge_verify_and_apply",
        description=(
            "Preview caller proposals or apply eligible edits. Partial writes are possible. "
            "Use expected_old_value. Check preview_fixes, applied_fixes and suggested_fixes."
        ),
        annotations=_WRITE_ANNOTATIONS,
    )(dataforge_verify_and_apply)
    mcp.tool(
        name="dataforge_agent_repair",
        description=(
            "Generate repairs and optionally write them. The default hosted policy can send "
            "data to a model provider even in dry_run. Set policy to deterministic to avoid it."
        ),
        annotations=_WRITE_ANNOTATIONS.model_copy(update={"openWorldHint": True}),
    )(dataforge_agent_repair)
    mcp.tool(
        name="dataforge_revert",
        description=(
            "Restore a journaled transaction by txn_id. This writes data independently of "
            "the apply switch. CSV recovery requires the snapshot and matching post-state."
        ),
        annotations=_WRITE_ANNOTATIONS,
    )(dataforge_revert)
    return mcp


def _is_loopback_host(host: str) -> bool:
    """Return True only for loopback bind addresses."""
    return host.strip().lower() in {"127.0.0.1", "localhost", "::1"}


def _wrap_http_bearer_auth(server: Any, token: str) -> None:
    """Require Authorization: Bearer <token> on HTTP transport requests."""
    import hmac

    expected = f"Bearer {token}".encode()
    app = getattr(server, "streamable_http_app", None)
    if callable(app):
        original_factory = app

        def _authenticated_app() -> Any:
            asgi_app = original_factory()

            async def _middleware(scope: Any, receive: Any, send: Any) -> None:
                if scope.get("type") == "http":
                    headers = dict(scope.get("headers") or ())
                    auth = headers.get(b"authorization", b"")
                    if not hmac.compare_digest(auth, expected):
                        await send(
                            {
                                "type": "http.response.start",
                                "status": 401,
                                "headers": [(b"content-type", b"application/json")],
                            }
                        )
                        await send(
                            {
                                "type": "http.response.body",
                                "body": b'{"error":"unauthorized"}',
                            }
                        )
                        return
                await asgi_app(scope, receive, send)

            return _middleware

        server.streamable_http_app = _authenticated_app


def serve(
    *,
    transport: TransportLiteral = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    enable_apply: bool = False,
    allowed_roots: list[str] | None = None,
    approval_root: Path | None = None,
    invoice_authorization: Path | None = None,
    invoice_report_authorization: Path | None = None,
    allow_non_loopback_http: bool = False,
) -> None:
    """Run the DataForge MCP server."""
    import logging
    import os

    configure_mcp_security(enable_apply=enable_apply, allowed_roots=allowed_roots)
    if transport == "streamable-http":
        http_token = os.environ.get("DATAFORGE_MCP_HTTP_TOKEN", "").strip()
        if not _is_loopback_host(host) and (not allow_non_loopback_http or not http_token):
            raise ValueError(
                "Refusing non-loopback streamable-http bind without "
                "--allow-non-loopback-http and DATAFORGE_MCP_HTTP_TOKEN."
            )
        logging.getLogger(__name__).warning(
            "streamable-http MCP transport is unqualified per docs/operator/support.json."
        )
    if invoice_authorization is not None and (
        approval_root is None or enable_apply or transport != "stdio" or not allowed_roots
    ):
        raise ValueError(
            "Invoice reconciliation requires stdio approval mode with an allowed root."
        )
    if invoice_report_authorization is not None and (
        approval_root is None or enable_apply or transport != "stdio" or not allowed_roots
    ):
        raise ValueError(
            "Invoice report verification requires stdio approval mode with an allowed root."
        )
    server = create_server(
        host=host,
        port=port,
        approval_root=approval_root,
        invoice_authorization=invoice_authorization,
        invoice_report_authorization=invoice_report_authorization,
    )
    if transport == "streamable-http":
        http_token = os.environ.get("DATAFORGE_MCP_HTTP_TOKEN", "").strip()
        if http_token:
            _wrap_http_bearer_auth(server, http_token)
    server.run(transport=transport)


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for the console script."""
    parser = argparse.ArgumentParser(prog="dataforge-mcp")
    subparsers = parser.add_subparsers(dest="command")
    serve_parser = subparsers.add_parser("serve", help="Start the MCP server.")
    serve_parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport to use.",
    )
    serve_parser.add_argument("--host", default="127.0.0.1", help="HTTP host.")
    serve_parser.add_argument("--port", default=8000, type=int, help="HTTP port.")
    serve_parser.add_argument(
        "--enable-apply",
        action="store_true",
        help="Enable general repair apply mode. Staging, revert and provider calls are separate.",
    )
    serve_parser.add_argument(
        "--allowed-root",
        action="append",
        dest="allowed_roots",
        help="Filesystem root that MCP tools may read or mutate. May be repeated.",
    )
    serve_parser.add_argument(
        "--approval-root",
        type=Path,
        help="Serve only operator-approved writes from this local directory over stdio.",
    )
    serve_parser.add_argument(
        "--invoice-authorization",
        type=Path,
        help="Enable reconciliation using this operator-owned authorization file.",
    )
    serve_parser.add_argument(
        "--invoice-report-authorization",
        type=Path,
        help="Enable invoice report verification using this operator-owned authorization file.",
    )
    serve_parser.add_argument(
        "--allow-non-loopback-http",
        action="store_true",
        help="Allow non-loopback streamable-http bind when DATAFORGE_MCP_HTTP_TOKEN is also set.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    """Console entry point for ``dataforge-mcp``."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        raise SystemExit(0)
    if args.command == "serve":
        if args.approval_root is not None and (
            args.enable_apply or args.transport != "stdio" or not args.allowed_roots
        ):
            parser.error("--approval-root needs stdio and --allowed-root. Omit --enable-apply.")
        try:
            serve(
                transport=args.transport,
                host=args.host,
                port=args.port,
                enable_apply=args.enable_apply,
                allowed_roots=args.allowed_roots,
                approval_root=args.approval_root,
                invoice_authorization=args.invoice_authorization,
                invoice_report_authorization=args.invoice_report_authorization,
                allow_non_loopback_http=args.allow_non_loopback_http,
            )
        except ValueError as exc:
            parser.error(str(exc))
        return
    parser.error(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()
