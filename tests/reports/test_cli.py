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
    result = json.loads(run("simulate", str(ROOT)).stdout)
    assert result["mode"] == "shadow"
    assert len(result["changes"]) == 6
    assert any(r["after"] == 204000 and len(r["depends_on"]) == 4 for r in result["changes"])
    assert json.loads(run("discover", str(ROOT)).stdout)["requires_confirmation"]
    assert json.loads(run("investigate", str(ROOT)).stdout)["status"] == "disabled"
    assert json.loads(run("inspect", str(ROOT)).stdout)["mode"] == "shadow"
