"""Package already captured synthetic incidents. The digest list is checked separately against hosted job logs."""

import json
import sys
from pathlib import Path

from scripts.ci.actual.readback import check, verify

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests/fixtures/duplicate_import"
WEB = ROOT / "playground/web/public/recovery"
ANCHORS = json.loads((FIXTURE / "anchors.json").read_bytes())


def grade(label, trace):
    job, anchor = ANCHORS["jobs"][label]
    check(all(trace[k] == ANCHORS[k] for k in ("run", "candidate", "attempt")), "wrong run")
    return {"run": trace["run"], "job": job, "grade": verify(trace, anchor), "trace": trace}


def read_bundle():
    return json.loads(
        (WEB / "receipts.js")
        .read_text(encoding="utf-8")
        .strip()
        .removeprefix("const receipts = ")
        .removesuffix(";")
    )


if __name__ == "__main__":
    by_head = {}
    for path in Path(sys.argv[1]).glob("actual-*/incident.json"):
        trace = json.loads(path.read_bytes())
        by_head[trace["head"]] = trace
    bundle = {
        label: grade(label, by_head[anchor]) for label, (_, anchor) in ANCHORS["jobs"].items()
    }
    (WEB / "receipts.js").write_text(
        "const receipts = " + json.dumps(bundle, separators=(",", ":")) + ";\n", encoding="utf-8"
    )
