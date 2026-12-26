"""The documented journey command must exist and refuse a skipped write."""

from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
JOURNEYS = PROJECT_ROOT / "docs" / "operator" / "journeys.py"
README = PROJECT_ROOT / "docs" / "operator" / "README.md"


def test_journeys_script_is_stdlib_only_and_documents_the_red_check() -> None:
    source = JOURNEYS.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported.update(
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    )
    assert imported <= {
        "argparse",
        "csv",
        "hashlib",
        "io",
        "json",
        "os",
        "shutil",
        "subprocess",
        "sys",
        "tempfile",
        "pathlib",
        "typing",
        "__future__",
    }
    readme = README.read_text(encoding="utf-8")
    assert "python -I docs/operator/journeys.py" in readme
    assert "--plant skip-repair" in readme
    assert "--plant-all" in readme
    assert '"skip-repair"' in source
    assert "every other journey must still pass" in source
    assert "interrupted_write" in source
    assert "mcp_batch" in source
    assert "dbt_batch" in source
