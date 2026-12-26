"""Exercise the filesystem boundary used by the general MCP server."""

from pathlib import Path

import pytest
from dataforge_mcp._workspace_io import open_regular
from dataforge_mcp.tools import configure_mcp_security, dataforge_profile


def test_staging_refuses_shared_writable_directory(tmp_path: Path) -> None:
    configure_mcp_security(allowed_roots=[tmp_path])
    source = tmp_path / "input.csv"
    source.write_text("id,value\n1,test\n", encoding="utf-8")
    stage = tmp_path / ".dataforge" / "staging"
    stage.mkdir(parents=True)
    stage.chmod(0o777)

    with pytest.raises(ValueError, match="writable only by the server user"):
        dataforge_profile(str(source), stage_to_disk=True)
    assert list(stage.iterdir()) == []


def test_staging_replaces_artifact_with_private_file(tmp_path: Path) -> None:
    configure_mcp_security(allowed_roots=[tmp_path])
    source = tmp_path / "input.csv"
    source.write_text("id,value\n1,test\n", encoding="utf-8")
    result = dataforge_profile(str(source), stage_to_disk=True)
    assert result.staging_path is not None
    artifact = Path(result.staging_path)
    expected = artifact.read_bytes()
    artifact.write_bytes(b"old artifact")
    artifact.chmod(0o644)

    assert dataforge_profile(str(source), stage_to_disk=True).staging_path == str(artifact)
    assert artifact.read_bytes() == expected
    assert artifact.stat().st_mode & 0o777 == 0o600
    assert list(artifact.parent.iterdir()) == [artifact]


def test_open_file_remains_bound_to_original_object(tmp_path: Path) -> None:
    source = tmp_path / "input.csv"
    source.write_bytes(b"id,value\n1,original\n")

    with open_regular(source) as handle:
        source.rename(tmp_path / "renamed.csv")
        source.write_bytes(b"id,value\n1,replacement\n")
        assert handle.read() == b"id,value\n1,original\n"
