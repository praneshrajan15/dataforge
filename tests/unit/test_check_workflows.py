"""Regression tests for scripts/ci/check_workflows.py supply-chain guards."""

from __future__ import annotations

from pathlib import Path

from scripts.ci.check_workflows import check_workflow_file, check_workflows_dir


def _write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def test_repo_workflows_pass_all_checks() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    errors = check_workflows_dir(repo_root / ".github" / "workflows")
    assert errors == [], "\n".join(errors)


def test_rejects_unpinned_action_and_missing_persist_credentials(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "bad.yml",
        """
name: bad
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
""",
    )
    errors = "\n".join(check_workflow_file(path))
    assert "unpinned action" in errors
    assert "persist-credentials: false" in errors


def test_rejects_id_token_without_environment_and_pip_upgrade(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "pub.yml",
        """
name: pub
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  publish:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
      id-token: write
    steps:
      - run: python -m pip install --upgrade build
""",
    )
    errors = "\n".join(check_workflow_file(path))
    assert "must declare an environment" in errors
    assert "pip install --upgrade" in errors


def test_rejects_extra_index_url_without_no_deps_and_token_clone(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "supply.yml",
        """
name: supply
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  run:
    runs-on: ubuntu-24.04
    steps:
      - run: pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ pkg
      - run: git clone https://user:${HF_TOKEN}@huggingface.co/spaces/org/repo out
""",
    )
    errors = "\n".join(check_workflow_file(path))
    assert "--extra-index-url without --no-deps" in errors
    assert "token directly in a git clone URL" in errors


def test_rejects_deleted_codex_branch_and_missing_permissions(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "stale.yml",
        """
name: stale
on:
  push:
    branches: [codex/old-branch]
jobs:
  run:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
""",
    )
    errors = "\n".join(check_workflow_file(path))
    assert "deleted branch" in errors
    assert "missing explicit top-level permissions" in errors
    assert "unpinned or disallowed runs-on" in errors


def test_rejects_pypi_publish_inside_reusable_workflow(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "_reusable-pub.yml",
        """
name: Reusable publish
on:
  workflow_call:
permissions:
  contents: read
jobs:
  publish:
    runs-on: ubuntu-24.04
    environment: pypi
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086
""",
    )
    errors = "\n".join(check_workflow_file(path))
    assert "reusable workflow must not invoke pypa/gh-action-pypi-publish" in errors
