"""Tests for agent-native discovery surfaces (`llms.txt` and `SKILL.md`)."""

from __future__ import annotations

import inspect
import json
import re
import shlex
from pathlib import Path

import pytest
import yaml
from dataforge_mcp import tools as mcp_tools
from dataforge_mcp.server import create_server
from typer.testing import CliRunner

from dataforge import cli

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SKILL = _REPO_ROOT / ".agents" / "skills" / "dataforge-verify" / "SKILL.md"
_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
_DECIMAL_FIGURE_RE = re.compile(r"(?<![\w.])(\d+\.\d{2,})(?![\w.])")


def test_llms_txt_conforms_and_all_links_resolve() -> None:
    llms_path = _REPO_ROOT / "llms.txt"
    assert llms_path.is_file(), "llms.txt must exist at repository root"
    text = llms_path.read_text(encoding="utf-8")
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    assert lines[0] == "# DataForge"
    assert lines[1].startswith("> ")
    assert any(line.startswith("## ") for line in lines)

    links = _LINK_RE.findall(text)
    assert len(links) >= 10
    for target in links:
        assert not target.startswith(("http://", "https://")), (
            f"Expected repo-local documentation link in llms.txt, got {target!r}"
        )
        resolved = (_REPO_ROOT / target).resolve()
        assert resolved.exists(), f"Broken link in llms.txt: {target!r}"

    # Zero unregistered decimal claims or retired names in llms.txt
    assert not _DECIMAL_FIGURE_RE.findall(text)
    lowered = text.lower()
    assert "beers" not in lowered
    assert "data_quality_env" not in lowered


def test_dataforge_verify_skill_frontmatter_and_command_truth() -> None:
    assert _SKILL.is_file()
    raw = _SKILL.read_text(encoding="utf-8")
    line_count = len(raw.splitlines())
    assert line_count <= 80, f"SKILL.md must stay concise (<=80 lines), got {line_count}"

    assert raw.startswith("---\n")
    _, frontmatter_str, body = raw.split("---\n", maxsplit=2)
    meta = yaml.safe_load(frontmatter_str)
    assert isinstance(meta, dict)
    assert set(meta) <= {"name", "description", "license", "allowed-tools", "metadata"}
    assert meta.get("name") == "dataforge-verify"
    assert isinstance(meta.get("description"), str) and 40 <= len(meta["description"]) <= 1024
    assert not set("<>") & set(meta["description"])
    assert "[TODO:" not in raw
    for target in _LINK_RE.findall(body):
        assert (_SKILL.parent / target.split("#", 1)[0]).resolve().is_file(), target

    registered_cli = cli.command_names()
    for subcmd in (
        "quickstart",
        "profile",
        "verify-apply",
        "attest",
        "revert",
        "approve-batch",
        "apply-batch",
        "batch-status",
        "undo-batch",
    ):
        assert subcmd in registered_cli
        assert f"dataforge {subcmd}" in body

    server = create_server()
    assert server.name == "DataForge"
    expected_params_by_tool = {
        "dataforge_profile": {"path", "summary_only", "limit", "offset", "stage_to_disk"},
        "dataforge_detect_errors": {"path", "limit", "offset"},
        "dataforge_review_rank": {"path", "max_cells"},
        "dataforge_verify_fix": {"fix_spec"},
        "dataforge_verify_and_apply": {"path", "fixes", "mode", "schema_path", "confirm"},
        "dataforge_agent_repair": {"mode", "schema_path", "confirm_escalations"},
        "dataforge_apply_repairs": {"path", "mode"},
        "dataforge_revert": {"txn_id"},
    }
    for tool_name, expected_params in expected_params_by_tool.items():
        assert tool_name in body
        fn = getattr(mcp_tools, tool_name)
        actual_params = set(inspect.signature(fn).parameters)
        assert expected_params <= actual_params, (
            f"{tool_name} signature {actual_params} missing documented params {expected_params}"
        )
    assert "dataforge_apply_approved_batch" in body


@pytest.mark.parametrize(
    ("current", "reason"), [("10", "safety_escalation"), ("11", "stale_precondition")]
)
def test_skill_preview_respects_consent_and_freshness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, current: str, reason: str
) -> None:
    """Exercise the documented proposal and preview verbatim against two source editions."""
    monkeypatch.chdir(tmp_path)
    body = _SKILL.read_text(encoding="utf-8")
    (proposal,) = re.findall(r"```json\n(.*?)\n```", body, flags=re.S)
    (preview,) = re.findall(r"```bash\n(.*?)\n```", body, flags=re.S)
    command, subcommand, *args = shlex.split(preview)
    assert (command, subcommand) == ("dataforge", "verify-apply")
    assert "--dry-run" in args
    assert not {"--apply", "--allow-unproven", "--confirm-escalations"} & set(args)
    csv = tmp_path / "data.csv"
    original = f"id,score\n1,{current}\n2,20\n3,30\n".encode()
    csv.write_bytes(original)
    (tmp_path / "schema.json").write_text('{"columns":{"score":"float"}}', encoding="utf-8")
    (tmp_path / "fixes.json").write_text(proposal, encoding="utf-8")
    result = CliRunner().invoke(cli.app, [subcommand, *args])
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    receipt = payload["receipt"]
    assert receipt["applied"] is False
    assert not receipt["txn_id"] and not payload.get("attestation")
    assert [item["review_reason"] for item in receipt["suggested_fixes"]] == [reason]
    assert csv.read_bytes() == original
