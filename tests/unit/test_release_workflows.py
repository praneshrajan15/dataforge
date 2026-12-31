"""Release workflow guard tests for PyPI and TestPyPI publishing."""

from __future__ import annotations

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_pypi_workflow_refuses_prerelease_versions() -> None:
    """The real PyPI workflow must not publish RC metadata by accident."""
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "publish-dataforge.yml").read_text(
        encoding="utf-8"
    )

    assert r're.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", requested)' in workflow
    assert 'project["version"]) != ("dataforge_07", requested)' in workflow
    assert "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086" in workflow
    assert "repository-url: https://test.pypi.org/legacy/" not in workflow


def test_core_pypi_promotion_waits_for_qualification() -> None:
    """PRs can qualify artifacts, and production uploads those exact artifacts."""
    workflows = PROJECT_ROOT / ".github" / "workflows"
    publisher = yaml.load(
        (workflows / "publish-dataforge.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert publisher["on"]["pull_request"]["branches"] == ["main"]
    assert set(publisher["on"]) == {"pull_request", "push"}
    assert publisher["on"]["push"] == {"tags": ["v*"]}
    jobs = publisher["jobs"]
    assert jobs["qualify"]["uses"] == "./.github/workflows/installed-release-gate.yml"
    assert set(jobs["publish"]["needs"]) == {"release", "qualify"}
    assert jobs["publish"]["if"] == "github.event_name == 'push' && github.event.created"
    assert any(
        "commits/$GITHUB_REF_NAME" in step.get("run", "") for step in jobs["publish"]["steps"]
    )
    assert "id-token" not in publisher["permissions"]
    assert jobs["publish"]["permissions"]["id-token"] == "write"
    assert any(
        "sha256sum --check --strict" in step.get("run", "") for step in jobs["publish"]["steps"]
    )
    assert "publish" in jobs["pypi-smoke"]["needs"]
    assert any(
        "verify-pypi observations" in step.get("run", "") for step in jobs["pypi-smoke"]["steps"]
    )


def test_testpypi_workflow_uses_trusted_publishing_and_installed_smoke() -> None:
    """The TestPyPI workflow publishes only to TestPyPI and smokes the artifact."""
    workflow = (PROJECT_ROOT / ".github" / "workflows" / "publish-testpypi.yml").read_text(
        encoding="utf-8"
    )

    assert "workflow_dispatch:" in workflow
    assert "environment: testpypi" in workflow
    assert "id-token: write" in workflow
    assert "repository-url: https://test.pypi.org/legacy/" in workflow
    assert "--extra-index-url https://pypi.org/simple/" in workflow
    assert 'Path("pyproject.toml")' in workflow
    assert '"dataforge_07[bench]==${PACKAGE_VERSION}"' in workflow
    assert "dataforge_07==0.1.0" not in workflow
    assert "scripts/ci/installed_cli_smoke.py" in workflow
    assert "dataforge-testpypi-installed-cli-smoke" in workflow


def test_all_dataforge07_publish_workflows_exist_and_use_oidc() -> None:
    """Every public distribution must have direct TestPyPI and PyPI Trusted Publishing workflows."""
    workflow_dir = PROJECT_ROOT / ".github" / "workflows"
    assert not (workflow_dir / "_publish-package.yml").exists()
    for path in workflow_dir.glob("*.y*ml"):
        assert "_publish-package.yml" not in path.read_text(encoding="utf-8"), path

    workflows = {
        "dataforge_07": ("publish-testpypi.yml", "publish-dataforge.yml", "v*"),
        "dataforge_07_mcp": (
            "publish-dataforge-mcp-testpypi.yml",
            "publish-dataforge-mcp.yml",
            "dataforge-mcp-v*",
        ),
        "dataforge_07_evals": (
            "publish-dataforge-evals-testpypi.yml",
            "publish-dataforge-evals.yml",
            "dataforge-evals-v*",
        ),
        "dataforge_07_dbt": (
            "publish-dataforge-dbt-testpypi.yml",
            "publish-dataforge-dbt.yml",
            "dataforge-dbt-v*",
        ),
        "dataforge_07_agent_patterns": (
            "publish-dataforge-agent-patterns-testpypi.yml",
            "publish-dataforge-agent-patterns.yml",
            "dataforge-agent-patterns-v*",
        ),
    }
    registry_smoke_satellites = {"dataforge_07_mcp", "dataforge_07_dbt"}
    for package, (testpypi_name, pypi_name, tag_glob) in workflows.items():
        testpypi_text = (workflow_dir / testpypi_name).read_text(encoding="utf-8")
        pypi_text = (workflow_dir / pypi_name).read_text(encoding="utf-8")
        assert "==0.1.0" not in pypi_text
        assert tag_glob in pypi_text

        if package == "dataforge_07":
            assert "environment: testpypi" in testpypi_text
            assert "id-token: write" in testpypi_text
            assert "repository-url: https://test.pypi.org/legacy/" in testpypi_text
            assert package in testpypi_text
            assert "workflow_dispatch:" in testpypi_text

            assert "environment: pypi" in pypi_text
            assert "id-token: write" in pypi_text
            assert "repository-url: https://test.pypi.org/legacy/" not in pypi_text
            assert package in pypi_text
            assert "installed-release-gate.yml" in pypi_text
            assert "RELEASE_VERSION" in pypi_text
            continue

        # PyPI Trusted Publishing rejects reusable workflows (`job_workflow_ref` mismatch),
        # so every satellite calls pypa/gh-action-pypi-publish directly in its own file.
        testpypi = yaml.load(testpypi_text, Loader=yaml.BaseLoader)
        pypi = yaml.load(pypi_text, Loader=yaml.BaseLoader)
        assert "workflow_dispatch" in testpypi["on"]
        assert set(pypi["on"]) == {"push", "workflow_dispatch"}
        assert pypi["on"]["push"] == {"tags": [tag_glob]}

        for label, doc, text, env_name in (
            ("testpypi", testpypi, testpypi_text, "testpypi"),
            ("pypi", pypi, pypi_text, "pypi"),
        ):
            assert "id-token" not in doc["permissions"], f"{package} {label}"
            assert set(doc["jobs"]) == {"build", "publish", "smoke"}, f"{package} {label}"
            assert "id-token" not in doc["jobs"]["build"]["permissions"]
            assert "id-token" not in doc["jobs"]["smoke"]["permissions"]
            assert doc["jobs"]["publish"]["environment"] == env_name
            assert doc["jobs"]["publish"]["permissions"] == {
                "contents": "read",
                "id-token": "write",
            }
            assert "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086" in text
            assert "sha256sum --check --strict" in text
            assert "re.fullmatch(" in text
            assert "_publish-package.yml" not in text
            if env_name == "testpypi":
                assert "repository-url: https://test.pypi.org/legacy/" in text
            else:
                assert "repository-url: https://test.pypi.org/legacy/" not in text

            if package in registry_smoke_satellites:
                assert "core-dist" in text
                assert "scripts/ci/registry_approval_smoke.py" in text
                if package == "dataforge_07_dbt":
                    assert "scripts/ci/installed_package_smoke.py" in text
            else:
                assert "core-dist" not in text
                assert "scripts/ci/installed_package_smoke.py" in text
                assert "--no-deps" in text
                assert "--only-binary=:all:" in text
