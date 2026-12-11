"""Executable MCP server for DataForge."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
from typing import Literal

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
_REVERSIBLE_WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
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
    invoice_report_repair: Path | None = None,
) -> FastMCP:
    """Create a FastMCP server with all DataForge tools registered."""
    if invoice_authorization is not None and approval_root is None:
        raise ValueError("Invoice reconciliation requires an operator approval directory.")
    if invoice_report_authorization is not None and approval_root is None:
        raise ValueError("Invoice report verification requires an operator approval directory.")
    if invoice_report_repair is not None:
        if (
            approval_root is None
            or invoice_authorization is not None
            or invoice_report_authorization is not None
        ):
            raise ValueError("Whole-report repair requires exclusive approval mode.")
        return _report_server(approval_root, invoice_report_repair)
    mcp = FastMCP(
        "DataForge",
        instructions=(
            "Execute exact CSV batches already approved by the local operator."
            if approval_root is not None
            else "DataForge is a neuro-symbolic tabular verification and repair guardrail. "
            "Use read-only tools (profile, detect_errors, review_rank, verify_fix) to inspect "
            "and dry-check candidate edits, and reversible transaction tools "
            "(verify_and_apply, apply_repairs, agent_repair, revert) to commit proven repairs "
            "with offline-verifiable in-toto/DSSE attestations."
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
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=False,
            ),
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
            from dataforge.cli.emit import invoice_repair_result
            from dataforge.invoice_reconciliation import (
                InvoiceSourceAuthorization,
                reconcile_invoice_csv,
            )

            policy = InvoiceSourceAuthorization.load(invoice_authorization, state_root=state_root)
            _resolve_csv_path(policy.target)

            @mcp.tool(
                name="dataforge_reconcile_csv",
                description="Reconcile the single CSV configured by the local operator.",
                annotations=_REVERSIBLE_WRITE_ANNOTATIONS,
            )
            def reconcile_csv(
                mode: Literal["preview", "apply"] = "preview",
                expected_target_sha256: str | None = None,
            ) -> dict[str, object]:
                receipt = reconcile_invoice_csv(
                    policy,
                    state_root=state_root,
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
            "Read-only table overview: row/column shape, issue counts by type, and optional "
            "paged or disk-staged (.dataforge/staging/) issue lists."
        ),
        annotations=_READ_ANNOTATIONS,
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
            "Read-only single-cell dry check: run SafetyFilter and N-version (Z3 + Direct) "
            "verification on one proposed fix without mutating disk."
        ),
        annotations=_READ_ANNOTATIONS,
    )(dataforge_verify_fix)
    mcp.tool(
        name="dataforge_review_rank",
        description=(
            "Read-only triage queue ordering: rank detected cells highest-error-likelihood "
            "first without proposing or writing repair values."
        ),
        annotations=_READ_ANNOTATIONS,
    )(dataforge_review_rank)
    mcp.tool(
        name="dataforge_apply_repairs",
        description=(
            "Run DataForge's deterministic repair pipeline (dry_run or reversible journaled "
            "apply) under an optional authoritative schema, emitting an in-toto attestation."
        ),
        annotations=_REVERSIBLE_WRITE_ANNOTATIONS,
    )(dataforge_apply_repairs)
    mcp.tool(
        name="dataforge_verify_and_apply",
        description=(
            "External agent guardrail: verify caller-supplied cell edits and journal-commit "
            "only schema-proven fixes with an offline-verifiable DSSE attestation."
        ),
        annotations=_REVERSIBLE_WRITE_ANNOTATIONS,
    )(dataforge_verify_and_apply)
    mcp.tool(
        name="dataforge_agent_repair",
        description=(
            "Autonomous multi-step repair: apply the deterministic floor then run a bounded "
            "residual agent policy under verified reversible transactions and attestation."
        ),
        annotations=_REVERSIBLE_WRITE_ANNOTATIONS,
    )(dataforge_agent_repair)
    mcp.tool(
        name="dataforge_revert",
        description=(
            "Byte-identical rollback: verify the append-only hash-chain journal and restore "
            "a CSV to its exact pre-transaction bytes by txn_id."
        ),
        annotations=_REVERSIBLE_WRITE_ANNOTATIONS,
    )(dataforge_revert)
    return mcp


def _report_server(root: Path, contract: Path) -> FastMCP:
    """Restrict delegated report repair to one operation and its delivery check."""
    from dataforge.invoice_report_repair import reconcile_invoice_report

    state = root.resolve()
    if not _allowed_roots() or any(
        state.is_relative_to(r) or r.is_relative_to(state) for r in _allowed_roots()
    ):
        raise ValueError("Keep private operator state separate from the allowed data roots.")
    server = FastMCP("DataForge", instructions="Preview a complete report before applying changes.")

    @server.tool(
        name="dataforge_reconcile_invoice_report", annotations=_REVERSIBLE_WRITE_ANNOTATIONS
    )
    def repair_report(
        mode: Literal["preview", "apply"] = "preview",
        expected_preview_token: str | None = None,
    ) -> dict[str, object]:
        """Review an entire report or apply the authorized amount changes from its preview."""
        return reconcile_invoice_report(
            contract,
            state_root=state,
            mode=mode,
            expected_preview_token=expected_preview_token,
            allow_path=_ensure_under_allowed_root,
        )

    @server.tool(name="dataforge_verify_invoice_report", annotations=_READ_ANNOTATIONS)
    def verify_report_delivery(expected_stage_token: str) -> dict[str, object]:
        """Reopen the separate recipient using the stage token from a clean preview."""
        return reconcile_invoice_report(
            contract,
            state_root=state,
            delivery_token=expected_stage_token,
            allow_path=_ensure_under_allowed_root,
        )

    return server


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
    invoice_report_repair: Path | None = None,
) -> None:
    """Run the DataForge MCP server."""
    configure_mcp_security(enable_apply=enable_apply, allowed_roots=allowed_roots)
    if invoice_authorization is not None and (
        approval_root is None or enable_apply or transport != "stdio" or not allowed_roots
    ):
        raise ValueError(
            "Invoice reconciliation requires stdio approval mode with an allowed root."
        )
    if (invoice_report_authorization is not None or invoice_report_repair is not None) and (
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
        invoice_report_repair=invoice_report_repair,
    )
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
        help="Allow MCP clients to mutate CSV files through reversible transactions.",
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
        "--invoice-report-repair",
        type=Path,
        help="Expose only whole-report reconciliation and delivery verification.",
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
                invoice_report_repair=args.invoice_report_repair,
            )
        except ValueError as exc:
            parser.error(str(exc))
        return
    parser.error(f"Unknown command: {args.command}")


if __name__ == "__main__":
    main()
