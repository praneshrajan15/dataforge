"""Index observed machine records. The workflow conclusion remains authoritative."""

import hashlib
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

root = Path(os.environ["RUNNER_TEMP"])
out = root / "out"
index = Path("docs/operator/support.json")
matrix = json.loads(index.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


checks = {}
for suite in ("result", "invoices", "surfaces", "clients", "dispatch"):
    cases = ET.parse(out / f"{suite}.xml").findall(".//testcase")
    assert cases and not any(
        case.find(tag) is not None for case in cases for tag in ("skipped", "error", "failure")
    )
    checks[suite] = len(cases)
reports = (out / "observed").read_text().splitlines()
assert len(reports) == 11
for label in ("Group/3/2", "Group/3/3", "Local/3/2"):
    assert sum(line.startswith(f"READER {label} ") for line in reports) == 1
files = (
    "observed",
    "blank.seed",
    "blank.json",
    "transfer.json",
    "numeric.json",
    "authority.json",
    "replay.json",
    "transfer_replay.json",
    "numeric_replay.json",
    "signed.txt",
    "walkthrough",
    "journeys.json",
    "journeys-red.json",
    "journeys-red-all.json",
    "journeys-mcp.json",
    "journeys-dbt.json",
    "journeys-mcp-red.json",
    "evidence.json",
    "dispatch-inputs.json",
    "investigation.json",
    "turnover.json",
    "advisories.json",
    "result.xml",
    "dispatch.xml",
    "invoices.xml",
    "surfaces.xml",
    "clients.xml",
)
run = os.environ["GITHUB_RUN_ID"]
record = {
    "schema": 1,
    "revision": os.environ["GITHUB_SHA"],
    "run": f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run}",
    "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    "python": sys.version.split()[0],
    "support_sha256": sha(index),
    "distributions": {
        line.split()[1]: line.split()[0]
        for line in (root / "dist/manifest.sha256").read_text().splitlines()
    },
    "evidence": {name: sha(out / name) for name in files},
    "checks": checks,
    "effects": {row["id"]: row["status"] for row in matrix["effects"]},
}
(out / "manifest.json").write_text(json.dumps(record, indent=2, sort_keys=True))
print("EVIDENCE", json.dumps(record, sort_keys=True))
