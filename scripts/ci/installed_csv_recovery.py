"""Check the installed CLI after a process dies at a named CSV write boundary."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WORKER = """
import sys
import time
from pathlib import Path
from unittest.mock import patch

from dataforge import approved_batch
from dataforge.cli import app

operation, digest, state, target, reached, stage = sys.argv[1:]
write = approved_batch.atomic_write_bytes

def pause(path, data):
    if path != Path(target):
        return write(path, data)
    if stage == "after-replace":
        write(path, data)
    Path(reached).touch()
    while True:
        time.sleep(0.1)

with patch.object(approved_batch, "atomic_write_bytes", pause):
    app([operation, digest, "--state-root", state])
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-state",
        action="store_true",
        help="Check source-state reporting during interrupted apply and undo on candidate wheels.",
    )
    args = parser.parse_args()
    helpers = runpy.run_path(str(Path(__file__).with_name("installed_approved_batch.py")))
    api = helpers["command"]
    errors = []
    cases = (
        ("apply-batch", "before-replace", "before"),
        ("apply-batch", "after-replace", "intended_after"),
        ("undo-batch", "before-replace", "intended_after"),
        ("undo-batch", "after-replace", "before"),
    )
    if not args.source_state:
        cases = cases[:2]
    for operation, stage, source_state in cases:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            target = root / "invoice.csv"
            state = root / "private-state"
            reached = root / "reached"
            target.write_bytes(helpers["CSV"])
            digest = helpers["approve"](helpers["csv_plan"](target), state, root)
            record = state / "approved-batches" / f"{digest}.json"
            if operation == "undo-batch":
                api("dataforge", "apply-batch", digest, "--state-root", state, response="applied")
            worker = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    WORKER,
                    operation,
                    digest,
                    str(state),
                    str(target),
                    str(reached),
                    stage,
                ]
            )
            try:
                start = time.monotonic()
                while not reached.is_file():
                    if worker.poll() is not None or time.monotonic() - start > 30:
                        raise AssertionError(f"CLI did not reach {stage}")
                    time.sleep(0.05)
                expected = (
                    {"A": "100", "B": "40", "C": "1000"}
                    if source_state == "before"
                    else {"A": "90", "B": "50", "C": "1000"}
                )
                helpers["assert_csv"](target, expected)
                before_kill = target.read_bytes()
                intent = record.read_bytes()
                phase = "apply_pending" if operation == "apply-batch" else "undo_pending"
                assert json.loads(intent)["status"] == phase
                if operation == "apply-batch" and stage == "before-replace":
                    # Age both guards so the second one cannot hide a missed contention check.
                    for parent in (record.parent, target.parent):
                        (lock,) = (parent / ".dataforge" / "locks").iterdir()
                        os.utime(lock, (1, 1))
                    attempt = subprocess.run(
                        [
                            helpers["console_script"]("dataforge"),
                            "batch-status",
                            digest,
                            "--state-root",
                            str(state),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=20,
                        check=False,
                    )
                    blocked = attempt.returncode != 0 and "Timed out waiting" in attempt.stderr
                    print(f"{stage}: live holder kept its aged lock: {blocked}", flush=True)
                    if not blocked:
                        errors.append("The second operator entered while the first was alive.")
            finally:
                worker.kill()
                worker.wait(timeout=10)
            try:
                status = api(
                    "dataforge",
                    "batch-status",
                    digest,
                    "--state-root",
                    state,
                    response="unresolved",
                )
            except AssertionError as exc:
                print(f"{operation} {stage}: journal inspection failed after the kill: {exc}")
                errors.append(f"No reconciliation via CLI after {operation} {stage}.")
                continue
            observed = hashlib.sha256(before_kill).hexdigest()
            expected_digest = (
                "before_sha256" if source_state == "before" else "intended_after_sha256"
            )
            if args.source_state:
                assert status["source_state"] == source_state and status["recorded_phase"] == phase
            assert status["observed_sha256"] == status[expected_digest] == observed
            api(
                "dataforge",
                operation,
                digest,
                "--state-root",
                state,
                response="unresolved",
                success=False,
            )
            assert target.read_bytes() == before_kill
            assert record.read_bytes() == intent
            assert list(record.parent.glob("*.json")) == [record]
            print(
                f"{operation} {stage}: {source_state}, readback {observed}, repeat held",
                flush=True,
            )
    for failure in errors:
        print(failure, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
