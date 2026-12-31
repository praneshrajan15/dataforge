"""Enforce triggers, permissions, runner labels, action pins, and supply-chain rules on ALL workflows."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

AUTOMATIC = {
    "ci",
    "docs",
    "playground-container",
    "qualification",
    "report-recovery",
    "web",
}
PUBLISH = "playground-publish"
READ = {"contents": "read"}
SHA_RE = re.compile(r"[a-f0-9]{40}")
ALLOWED_RUNNERS = {"ubuntu-24.04", "windows-2022", "windows-2025", "${{ matrix.os }}"}
ALLOWED_MATRIX_OS = {"ubuntu-24.04", "windows-2022", "windows-2025"}
TOKEN_CLONE_RE = re.compile(r"git\s+clone\s+https://[^ \n]*\$\{?[A-Z0-9_]*TOKEN[A-Z0-9_]*\}?@")


def _check_run_script(script: str, path: Path, *, has_id_token: bool) -> list[str]:
    errors: list[str] = []
    if TOKEN_CLONE_RE.search(script):
        errors.append(f"{path}: embeds a token directly in a git clone URL")
    if "--extra-index-url" in script and "--no-deps" not in script:
        errors.append(
            f"{path}: uses --extra-index-url without --no-deps (dependency confusion risk)"
        )
    if has_id_token and re.search(r"\bpip\s+install\b.*--upgrade\b", script):
        errors.append(f"{path}: runs pip install --upgrade inside an id-token: write job")
    return errors


def check_workflow_file(path: Path) -> list[str]:
    """Validate one workflow YAML file and return a list of policy violations."""
    errors: list[str] = []
    name = path.stem
    source = path.read_text(encoding="utf-8")
    flow: Any = yaml.safe_load(source)
    if not isinstance(flow, dict):
        return [f"{path}: workflow must parse to a mapping"]

    # PyYAML accepts unquoted 'on' as the YAML 1.1 boolean True.
    events = flow.get("on", flow.get(True))
    if not isinstance(events, dict):
        if isinstance(events, (list, str)) and "push" in events:
            errors.append(f"{path}: unfiltered push trigger")
        return errors

    if "pull_request_target" in events:
        errors.append(f"{path}: pull_request_target is disallowed")
    if "workflow_run" in events:
        errors.append(f"{path}: workflow_run is disallowed")

    if "push" in events:
        push = events["push"]
        if not isinstance(push, dict):
            errors.append(f"{path}: push trigger must be a mapping")
        elif "branches" in push:
            branches = set(push["branches"])
            if not all(re.fullmatch(r"[a-zA-Z0-9_./-]+", b) for b in branches):
                errors.append(f"{path}: invalid branch filter {branches!r}")
            for b in branches:
                if b.startswith("codex/"):
                    errors.append(f"{path}: references deleted branch {b!r}")
            if "main" in branches and name in AUTOMATIC and set(push) != {"branches"}:
                errors.append(f"{path}: automatic main workflow must not path-filter push")
        elif set(push) != {"tags"}:
            errors.append(f"{path}: push trigger without branches must specify tags only")

    top_perms = flow.get("permissions")
    if not isinstance(top_perms, dict):
        errors.append(f"{path}: missing explicit top-level permissions")
        top_perms = {}
    elif top_perms != READ and not (
        set(top_perms) <= {"contents", "actions"} and top_perms.get("contents") == "read"
    ):
        errors.append(f"{path}: unexpected top-level permissions {top_perms!r}")

    if name == PUBLISH:
        if set(events) != {"workflow_dispatch"}:
            errors.append(f"{path}: playground-publish must be workflow_dispatch only")
        elif events["workflow_dispatch"]["inputs"]["revision"]["required"] is not True:
            errors.append(f"{path}: playground-publish revision input must be required")
        if set(flow.get("jobs", {})) != {"verify", "publish"}:
            errors.append(f"{path}: playground-publish jobs must be exactly verify and publish")
        verify = flow.get("jobs", {}).get("verify", {})
        if verify.get("uses") != "./.github/workflows/playground-container.yml":
            errors.append(f"{path}: verify must reuse playground-container.yml")
        if verify.get("with") != {"export_image": True}:
            errors.append(f"{path}: verify must pass export_image: true")
        if flow.get("jobs", {}).get("publish", {}).get("needs") != "verify":
            errors.append(f"{path}: publish must need verify")
    elif name in AUTOMATIC:
        allowed_events = {"push", "pull_request", "schedule", "workflow_call", "workflow_dispatch"}
        if not set(events) <= allowed_events:
            errors.append(f"{path}: unexpected events {set(events)!r}")
        if re.search(r"azure/login|docker push|secrets\.|id-token:", source):
            errors.append(f"{path}: automatic workflow must not hold secrets or id-token")

    jobs = flow.get("jobs", {})
    if not isinstance(jobs, dict) or not jobs:
        errors.append(f"{path}: workflow defines no jobs")
        return errors

    for label, job in jobs.items():
        if not isinstance(job, dict):
            continue
        permissions = job.get("permissions", top_perms)
        has_id_token = isinstance(permissions, dict) and permissions.get("id-token") == "write"

        if "uses" in job:
            reusable = str(job["uses"])
            if not reusable.startswith("./.github/workflows/") and (
                "@" not in reusable or not SHA_RE.fullmatch(reusable.rsplit("@", 1)[1])
            ):
                errors.append(f"{path} ({label}): reusable workflow must be local or SHA-pinned")
            if name == PUBLISH and label == "verify":
                if permissions != READ:
                    errors.append(f"{path} (verify): must have read-only permissions")
                cond = str(job.get("if", ""))
                if (
                    "github.ref == 'refs/heads/main'" not in cond
                    or "inputs.revision == github.sha" not in cond
                ):
                    errors.append(f"{path} (verify): must pin main and inputs.revision")
            continue

        if name == PUBLISH and label == "publish":
            cond = str(job.get("if", ""))
            for req in (
                "github.ref == 'refs/heads/main'",
                "inputs.revision == github.sha",
                "github.event_name == 'workflow_dispatch'",
            ):
                if req not in cond:
                    errors.append(f"{path} (publish): missing guard {req!r}")
            if permissions != {**READ, "id-token": "write"}:
                errors.append(f"{path} (publish): unexpected permissions {permissions!r}")
        elif has_id_token:
            if permissions != {**READ, "id-token": "write"}:
                errors.append(
                    f"{path} ({label}): id-token job has unexpected permissions {permissions!r}"
                )
        elif name in AUTOMATIC and permissions != READ:
            errors.append(f"{path} ({label}): automatic job must have read-only permissions")
        elif isinstance(permissions, dict) and any(
            k not in {"contents", "actions"} or v != "read" for k, v in permissions.items()
        ):
            errors.append(f"{path} ({label}): unexpected write permissions {permissions!r}")

        if has_id_token and not job.get("environment"):
            errors.append(f"{path} ({label}): id-token: write job must declare an environment")

        runner = job.get("runs-on")
        if runner not in ALLOWED_RUNNERS:
            errors.append(f"{path} ({label}): unpinned or disallowed runs-on {runner!r}")
        if runner == "${{ matrix.os }}":
            matrix = job.get("strategy", {}).get("matrix", {})
            matrix_os = set(matrix.get("os", []))
            if not matrix_os and "include" in matrix:
                matrix_os = {
                    str(item["os"])
                    for item in matrix.get("include", [])
                    if isinstance(item, dict) and "os" in item
                }
            if not matrix_os or not matrix_os <= ALLOWED_MATRIX_OS:
                errors.append(f"{path} ({label}): unpinned matrix os {matrix_os!r}")

        if job.get("continue-on-error"):
            errors.append(f"{path} ({label}): job-level continue-on-error is disallowed")

        for step in job.get("steps", []):
            if not isinstance(step, dict):
                continue
            if step.get("continue-on-error"):
                errors.append(f"{path} ({label}): step-level continue-on-error is disallowed")
            if "uses" in step:
                uses = str(step["uses"])
                if "workflow_call" in events and uses.startswith("pypa/gh-action-pypi-publish@"):
                    errors.append(
                        f"{path} ({label}): reusable workflow must not invoke "
                        "pypa/gh-action-pypi-publish (PyPI Trusted Publishing checks caller "
                        "job_workflow_ref)"
                    )
                if "@" not in uses:
                    errors.append(f"{path} ({label}): action {uses!r} missing ref")
                else:
                    action, ref = uses.rsplit("@", 1)
                    if not SHA_RE.fullmatch(ref):
                        errors.append(f"{path} ({label}): unpinned action {uses!r}")
                    if action == "actions/checkout":
                        with_block = step.get("with") or {}
                        if with_block.get("persist-credentials") is not False:
                            errors.append(
                                f"{path} ({label}): checkout missing persist-credentials: false"
                            )
            if "run" in step:
                errors.extend(_check_run_script(str(step["run"]), path, has_id_token=has_id_token))

    return errors


def check_workflows_dir(workflows_dir: Path) -> list[str]:
    """Validate all workflows in a directory and verify required workflow names exist."""
    errors: list[str] = []
    paths = sorted(workflows_dir.glob("*.y*ml"))
    found_names = {p.stem for p in paths}
    for required in sorted(AUTOMATIC | {PUBLISH}):
        if required not in found_names:
            errors.append(f"Missing required workflow: {required}.yml")
    for path in paths:
        errors.extend(check_workflow_file(path))
    return errors


def main() -> None:
    workflows_dir = Path(".github/workflows")
    errors = check_workflows_dir(workflows_dir)
    if errors:
        for err in errors:
            print(f"ERROR: {err}")
        raise SystemExit(1)
    count = len(list(workflows_dir.glob("*.y*ml")))
    print(
        f"Checked all {count} workflows: triggers, permissions, runner labels, SHA pins, and supply-chain rules OK"
    )


if __name__ == "__main__":
    main()
