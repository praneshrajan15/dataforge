"""Operator commands from an installed CLI."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent / "cases" / "weekly"


def run(*args):
    return subprocess.run(
        ["dataforge", "report", *args], capture_output=True, text=True, check=True
    )


def test_preview():
    forecast = json.loads(run("forecast", str(ROOT.parent / "forecast")).stdout)
    assert forecast["unchanged_delta_inclusive"] == [-936, 13464]
    assert forecast["suggested_threshold"] == 2265459335
    result = json.loads(run("simulate", str(ROOT)).stdout)
    assert result["mode"] == "shadow"
    assert len(result["changes"]) == 6
    assert result["interactions"][0]["largest_input_only"] == 203750
    assert result["interactions"][0]["remaining_difference"] == 250
    assert json.loads(run("discover", str(ROOT), "--history").stdout)["draft"]["max_edits"] == 6
    assert any(r["after"] == 204000 and len(r["depends_on"]) == 4 for r in result["changes"])
    assert json.loads(run("discover", str(ROOT)).stdout)["requires_confirmation"]
    assert json.loads(run("investigate", str(ROOT)).stdout)["status"] == "disabled"
    assert json.loads(run("inspect", str(ROOT)).stdout)["mode"] == "shadow"


def test_invalid_configuration_does_not_echo_values(tmp_path):
    (tmp_path / "contract.json").write_text('{"credential":"PRIVATE_TEST_MARKER"}')
    result = subprocess.run(
        ["dataforge", "report", "simulate", str(tmp_path)], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "PRIVATE_TEST_MARKER" not in result.stderr + result.stdout
    assert json.loads(result.stderr)["state"] == "held"
