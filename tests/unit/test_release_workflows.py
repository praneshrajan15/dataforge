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
    """Every public distribution must have TestPyPI and PyPI Trusted Publishing workflows."""
    workflow_dir = PROJECT_ROOT / ".github" / "workflows"
    reusable_text = (workflow_dir / "_publish-package.yml").read_text(encoding="utf-8")
    reusable = yaml.load(reusable_text, Loader=yaml.BaseLoader)

    # Shared satellite publisher invariants enforced once for all four side packages.
    assert "id-token" not in reusable["permissions"]
    publish_job = reusable["jobs"]["publish"]
    assert publish_job["environment"] == "${{ inputs.target }}"
    assert publish_job["permissions"]["id-token"] == "write"
    assert "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086" in reusable_text
    assert "repository-url: https://test.pypi.org/legacy/" in reusable_text
    assert "re.fullmatch(" in reusable_text
    assert "sha256sum --check --strict" in reusable_text
    assert "--no-deps" in reusable_text
    assert "scripts/ci/registry_approval_smoke.py" in reusable_text
    assert "scripts/ci/installed_package_smoke.py" in reusable_text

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
        elif package == "dataforge_07_mcp":
            # PyPI Trusted Publishing rejects reusable workflows (`job_workflow_ref` mismatch),
            # so MCP calls pypa/gh-action-pypi-publish directly in its registered workflow files.
            testpypi = yaml.load(testpypi_text, Loader=yaml.BaseLoader)
            pypi = yaml.load(pypi_text, Loader=yaml.BaseLoader)
            assert "workflow_dispatch" in testpypi["on"]
            assert "id-token" not in testpypi["permissions"]
            assert "id-token" not in pypi["permissions"]
            assert testpypi["jobs"]["publish"]["environment"] == "testpypi"
            assert testpypi["jobs"]["publish"]["permissions"]["id-token"] == "write"
            assert pypi["jobs"]["publish"]["environment"] == "pypi"
            assert pypi["jobs"]["publish"]["permissions"]["id-token"] == "write"
            assert (
                "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
                in testpypi_text
            )
            assert (
                "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086" in pypi_text
            )
            assert "repository-url: https://test.pypi.org/legacy/" in testpypi_text
            assert "repository-url: https://test.pypi.org/legacy/" not in pypi_text
            assert "scripts/ci/registry_approval_smoke.py" in testpypi_text
            assert "scripts/ci/registry_approval_smoke.py" in pypi_text
            assert "sha256sum --check --strict" in testpypi_text
            assert "sha256sum --check --strict" in pypi_text
            assert "re.fullmatch(" in pypi_text
            assert "_publish-package.yml" not in testpypi_text
            assert "_publish-package.yml" not in pypi_text
        else:
            testpypi = yaml.load(testpypi_text, Loader=yaml.BaseLoader)
            pypi = yaml.load(pypi_text, Loader=yaml.BaseLoader)
            assert "workflow_dispatch" in testpypi["on"]
            assert testpypi["jobs"]["release"]["permissions"] == {
                "contents": "read",
                "id-token": "write",
            }
            assert testpypi["jobs"]["release"]["uses"] == "./.github/workflows/_publish-package.yml"
            assert testpypi["jobs"]["release"]["with"]["package_name"] == package
            assert testpypi["jobs"]["release"]["with"]["target"] == "testpypi"

            assert pypi["jobs"]["release"]["permissions"] == {
                "contents": "read",
                "id-token": "write",
            }
            assert pypi["jobs"]["release"]["uses"] == "./.github/workflows/_publish-package.yml"
            assert pypi["jobs"]["release"]["with"]["package_name"] == package
            assert pypi["jobs"]["release"]["with"]["target"] == "pypi"
            assert pypi["jobs"]["release"]["with"]["tag_prefix"] == tag_glob.removesuffix("*")

            if package == "dataforge_07_dbt":
                assert (
                    testpypi["jobs"]["release"]["with"]["smoke_mode"] == "registry_approval_smoke"
                )
                assert pypi["jobs"]["release"]["with"]["smoke_mode"] == "registry_approval_smoke"
                assert testpypi["jobs"]["release"]["with"]["dist_name"] == "dataforge-07-dbt"
                assert pypi["jobs"]["release"]["with"]["dist_name"] == "dataforge-07-dbt"
