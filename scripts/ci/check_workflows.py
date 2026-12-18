"""Enforce the trigger and permission boundary on automatic main qualification."""

import re
from pathlib import Path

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
STAGING = "codex/session-8-business-understanding"


def main() -> None:
    automatic = set()
    manual = set()
    for path in sorted(Path(".github/workflows").glob("*.y*ml")):
        name = path.stem
        source = path.read_text(encoding="utf-8")
        flow = yaml.safe_load(source)
        # PyYAML accepts unquoted 'on' as the YAML 1.1 boolean True.
        events = flow.get("on", flow.get(True))
        if not isinstance(events, dict):
            assert "push" not in events, path
            continue
        if "push" in events:
            push = events["push"]
            assert isinstance(push, dict), path
            if "branches" in push:
                branches = set(push["branches"])
                assert all(re.fullmatch(r"[a-zA-Z0-9_./-]+", b) for b in branches), path
                if STAGING in branches and "main" not in branches:
                    assert "paths" in push, path
                if "main" in branches:
                    assert branches.issuperset({"main", STAGING}), path
                    assert set(push) == {"branches"}, path
                    automatic.add(name)
            else:
                assert set(push) == {"tags"}, path
        if name not in AUTOMATIC and name != PUBLISH:
            continue
        assert flow["permissions"] == READ, path
        if name == PUBLISH:
            manual.add(name)
            assert set(events) == {"workflow_dispatch"}
            assert events["workflow_dispatch"]["inputs"]["revision"]["required"] is True
            assert set(flow["jobs"]) == {"verify", "publish"}
            verify = flow["jobs"]["verify"]
            assert verify["uses"] == "./.github/workflows/playground-container.yml"
            assert verify["with"] == {"export_image": True}
            assert flow["jobs"]["publish"]["needs"] == "verify"
        else:
            assert set(events) <= {
                "push",
                "pull_request",
                "schedule",
                "workflow_call",
                "workflow_dispatch",
            }, path
            assert not re.search(r"azure/login|docker push|secrets\.|id-token:", source), path
        for label, job in flow["jobs"].items():
            permissions = job.get("permissions", flow["permissions"])
            if name == PUBLISH:
                assert "github.ref == 'refs/heads/main'" in job["if"]
                assert "inputs.revision == github.sha" in job["if"]
                if label == "verify":
                    assert permissions == READ
                    continue
                assert "github.event_name == 'workflow_dispatch'" in job["if"]
                assert permissions == {**READ, "id-token": "write"}
            else:
                assert permissions == READ, path
            assert job["runs-on"] == "ubuntu-24.04", path
            assert not job.get("continue-on-error"), path
            for step in job["steps"]:
                assert not step.get("continue-on-error"), path
                if "uses" in step:
                    action, ref = step["uses"].split("@")
                    assert re.fullmatch(r"[a-f0-9]{40}", ref), path
                    if action == "actions/checkout":
                        assert step["with"]["persist-credentials"] is False, path
    assert automatic == AUTOMATIC and manual == {PUBLISH}, (automatic, manual)
    print("Checked main and staging triggers, runner labels, pins and publication permissions")


if __name__ == "__main__":
    main()
