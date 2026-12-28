"""Regression tests for scripts/ci/check_repo_hygiene.py."""

from __future__ import annotations

from pathlib import Path

from scripts.ci.check_repo_hygiene import check_repo_hygiene


def test_repo_passes_hygiene_gate() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    errors = check_repo_hygiene(repo_root)
    assert errors == [], "\n".join(errors)


def test_detects_decoy_stale_url_missing_rfc_and_path_leak(tmp_path: Path) -> None:
    (tmp_path / "constitutions").mkdir()
    (tmp_path / "constitutions" / "default.yaml").write_text("hard_never: []\n", encoding="utf-8")
    (tmp_path / "dataforge-mcp").mkdir()
    (tmp_path / "dataforge-mcp" / "pyproject.toml").write_text(
        'Homepage = "https://github.com/Praneshrajan137/dataforge"\n',
        encoding="utf-8",
    )
    rfcs = tmp_path / "docs" / "docs" / "rfcs"
    rfcs.mkdir(parents=True)
    (rfcs / "RFC-999-test.md").write_text("# RFC\n", encoding="utf-8")
    (tmp_path / "docs" / "mkdocs.yml").write_text("nav: []\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(r"C:\Users\Pranesh\secret.json", encoding="utf-8")

    joined = "\n".join(check_repo_hygiene(tmp_path))
    assert "constitutions/default.yaml" in joined
    assert "Praneshrajan137" in joined
    assert "RFC-999-test.md" in joined
    assert "leaks personal local path" in joined
