"""Security regression tests for dataforge-mcp transport and root boundaries."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from dataforge_mcp import server as mcp_server
from dataforge_mcp import tools as mcp_tools


def test_refuses_non_loopback_streamable_http_without_flag_and_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATAFORGE_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(ValueError, match="non-loopback streamable-http"):
        mcp_server.serve(transport="streamable-http", host="0.0.0.0")

    with pytest.raises(ValueError, match="non-loopback streamable-http"):
        mcp_server.serve(
            transport="streamable-http",
            host="0.0.0.0",
            allow_non_loopback_http=True,
        )


def test_ensure_under_allowed_root_redacts_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n", encoding="utf-8")
    monkeypatch.setenv("DATAFORGE_MCP_ALLOWED_ROOTS", str(allowed))
    with pytest.raises(ValueError) as exc_info:
        mcp_tools._ensure_under_allowed_root(secret)
    msg = str(exc_info.value)
    assert str(secret) not in msg
    assert str(allowed) not in msg


def test_table_store_rejects_non_path_non_str_database_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dataforge.stores as stores_mod

    mcp_tools.configure_mcp_security(enable_apply=False, allowed_roots=[str(tmp_path)])
    monkeypatch.setattr(
        stores_mod,
        "store_from_uri",
        lambda *_a, **_kw: SimpleNamespace(database_path=12345),
    )
    with pytest.raises(ValueError, match="unsupported database_path type"):
        mcp_tools.dataforge_verify_and_apply(
            path=f"warehouse://duckdb?database={tmp_path / 'ignored.duckdb'}&relation=main.t",
            fixes=[{"row": 0, "column": "a", "new_value": "2"}],
            mode="dry_run",
        )


def test_table_store_enforces_root_for_str_database_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dataforge.stores as stores_mod

    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.duckdb"
    mcp_tools.configure_mcp_security(enable_apply=False, allowed_roots=[str(allowed)])
    monkeypatch.setattr(
        stores_mod,
        "store_from_uri",
        lambda *_a, **_kw: SimpleNamespace(database_path=str(outside)),
    )
    with pytest.raises(ValueError, match="outside configured MCP allowed roots"):
        mcp_tools.dataforge_verify_and_apply(
            path=f"warehouse://duckdb?database={outside}&relation=main.t",
            fixes=[{"row": 0, "column": "a", "new_value": "2"}],
            mode="dry_run",
        )


def test_revert_continues_past_symlink_escape_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dataforge

    bad_root = tmp_path / "bad"
    bad_root.mkdir()
    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}", encoding="utf-8")
    link = bad_root / "txn-2026-12-27-abcdef.jsonl"
    link.symlink_to(outside)

    mcp_tools.configure_mcp_security(enable_apply=False, allowed_roots=[str(bad_root)])
    monkeypatch.setattr(dataforge, "find_transaction_log", lambda *_a, **_kw: link)
    with pytest.raises(ValueError, match="outside configured MCP allowed roots"):
        mcp_tools.dataforge_revert("txn-2026-12-27-abcdef")
