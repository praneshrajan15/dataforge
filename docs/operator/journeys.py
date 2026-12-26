"""Run every installed DataForge journey and report pass or fail.

Install the core wheel, then from a matching checkout:

    python -I docs/operator/journeys.py

The script uses the ``dataforge`` console script next to the current interpreter.
It never takes a source path or credentials. Each journey reads the CSV, JSON
report, or restored bytes a person would actually keep. A command that exits 0
without changing or preserving those bytes is a failure.

``--plant skip-repair`` is the red check: it skips the authorized write and
requires the declared-repair journey to fail while every other journey still
passes. A green declared-repair result under that flag means the checker
cannot see a missing outcome.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


PREMISED_CSV = (
    b"id,state,city\n"
    b"1,MA,boston\n2,MA,boston\n3,MA,boston\n4,MA,boston\n5,MA,boston\n"
    b"6,MA,boston\n7,MA,boston\n8,MA,boston\n9,MA,boston\n10,MA,bostonn\n"
)
PREMISED_SCHEMA = (
    "columns: {id: string, state: string, city: string}\n"
    "functional_dependencies:\n  - determinant: [state]\n    dependent: city\n"
)
BATCH_CSV = b"id,amount\nA,100\nB,40\nC,1000\n"
VERIFY_CSV = b"id,score\n1,10\n2,20\n"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def cli_path() -> Path:
    name = "dataforge.exe" if os.name == "nt" else "dataforge"
    candidate = Path(sys.executable).with_name(name)
    if candidate.exists():
        return candidate
    found = shutil.which("dataforge")
    if found is None:
        raise SystemExit("Installed DataForge CLI is missing")
    return Path(found)


def run(
    folder: Path,
    *arguments: str,
    stdin: str | None = None,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(cli_path()), *arguments],
        cwd=folder,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def require_ok(result: subprocess.CompletedProcess[str], label: str) -> str:
    if result.returncode != 0:
        raise AssertionError(
            f"{label} exit {result.returncode}\n{result.stdout}\n{result.stderr}"
        )
    return result.stdout


def last_json(text: str) -> dict[str, Any]:
    decoder = json.JSONDecoder()
    payload, _ = decoder.raw_decode(text[text.find("{") :])
    if not isinstance(payload, dict):
        raise AssertionError(f"expected a JSON object, got {payload!r}")
    return payload


def read_rows(path: Path) -> list[list[str]]:
    with path.open(newline="") as handle:
        return list(csv.reader(handle, strict=True))


def expected_repaired_rows() -> list[list[str]]:
    rows = list(csv.reader(io.StringIO(PREMISED_CSV.decode())))
    rows[-1][-1] = "boston"
    return rows


def receipt_of(payload: dict[str, Any]) -> dict[str, Any]:
    receipt = payload.get("receipt", payload)
    if not isinstance(receipt, dict):
        raise AssertionError(payload)
    return receipt


def journey_identity(folder: Path) -> dict[str, Any]:
    version = require_ok(run(folder, "--version"), "version").strip()
    if not version.startswith("dataforge "):
        raise AssertionError(f"unexpected version output: {version!r}")
    return {"version": version}


def journey_declared_repair(folder: Path, *, plant_skip_repair: bool) -> dict[str, Any]:
    source = folder / "sites.csv"
    source.write_bytes(PREMISED_CSV)
    (folder / "sites.yaml").write_text(PREMISED_SCHEMA, encoding="utf-8")
    preview = last_json(
        require_ok(
            run(folder, "repair", "sites.csv", "--schema", "sites.yaml", "--dry-run", "--json"),
            "preview",
        )
    )
    if source.read_bytes() != PREMISED_CSV or receipt_of(preview)["applied"]:
        raise AssertionError("preview changed the file or claimed a write")
    if plant_skip_repair:
        if read_rows(source) != expected_repaired_rows():
            raise AssertionError("planted skip: declared repair did not reach the reader")
        return {"planted": True}
    applied = last_json(
        require_ok(
            run(folder, "repair", "sites.csv", "--schema", "sites.yaml", "--apply", "--json"),
            "apply",
        )
    )
    receipt = receipt_of(applied)
    observed_bytes = source.read_bytes()
    observed = read_rows(source)
    if not receipt["applied"]:
        raise AssertionError("declared repair reported no write")
    if observed != expected_repaired_rows():
        raise AssertionError(f"reader saw {observed!r}")
    if digest(observed_bytes) != receipt["post_sha256"]:
        raise AssertionError("receipt digest does not match the file a reader opens")
    audit = last_json(
        require_ok(run(folder, "audit", receipt["txn_id"], "--recovery", "--json"), "audit")
    )
    if audit["verdict"] != "verified" or audit["recovery"]["state"] != "no_pending_record":
        raise AssertionError(audit)
    undo = last_json(require_ok(run(folder, "revert", receipt["txn_id"], "--json"), "revert"))
    if not undo["ok"] or source.read_bytes() != PREMISED_CSV:
        raise AssertionError("revert did not restore the original bytes")
    return {
        "corrected": observed[-1],
        "unchanged_rows": len(observed) - 2,
        "original": digest(PREMISED_CSV),
        "verified": receipt["post_sha256"],
        "recovered": digest(source.read_bytes()),
    }


def journey_zero_write(folder: Path) -> dict[str, Any]:
    source = folder / "dirty.csv"
    source.write_bytes(PREMISED_CSV)
    result = run(folder, "repair", "dirty.csv", "--dry-run", "--json")
    if source.read_bytes() != PREMISED_CSV:
        raise AssertionError("unpremised repair changed the file")
    if not result.stdout.strip():
        raise AssertionError(
            f"unpremised repair emitted no JSON\n{result.stdout}\n{result.stderr}"
        )
    payload = last_json(result.stdout)
    receipt = receipt_of(payload)
    if receipt.get("applied"):
        raise AssertionError("unpremised repair claimed a write")
    outcome = receipt.get("machine_outcome") or payload.get("machine_outcome") or {}
    next_actions = outcome.get("next_actions") if isinstance(outcome, dict) else None
    if result.returncode != 1:
        raise AssertionError(f"unpremised preview exit {result.returncode}, expected 1")
    if not (isinstance(next_actions, list) and "needs_declared_premise" in next_actions):
        raise AssertionError(
            "unpremised repair did not name needs_declared_premise\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return {
        "bytes_unchanged": True,
        "returncode": result.returncode,
        "next_actions": next_actions,
    }


def journey_verify_apply(folder: Path) -> dict[str, Any]:
    source = folder / "scores.csv"
    source.write_bytes(VERIFY_CSV)
    fixes = folder / "fixes.json"
    fixes.write_text(
        json.dumps(
            [{"row": 0, "column": "score", "expected_old_value": "99", "new_value": "15"}]
        ),
        encoding="utf-8",
    )
    result = run(
        folder,
        "verify-apply",
        "scores.csv",
        "--fixes",
        "fixes.json",
        "--apply",
        "--json",
    )
    if source.read_bytes() != VERIFY_CSV:
        raise AssertionError("stale expected_old_value still changed the file")
    return {"stale_held": True, "returncode": result.returncode}


def _approval_digest(folder: Path, plan_path: Path, state: Path) -> str:
    shown = run(
        folder,
        "approve-batch",
        str(plan_path),
        "--state-root",
        str(state),
        stdin="\n",
    )
    for line in shown.stderr.splitlines():
        if line.startswith("SHA-256 "):
            digest_line = line.split()[-1]
            if len(digest_line) == 64:
                return digest_line
    raise AssertionError(f"approval digest missing:\n{shown.stdout}\n{shown.stderr}")


def journey_exact_batch(folder: Path) -> dict[str, Any]:
    target = folder / "invoices.csv"
    state = folder / "owner"
    target.write_bytes(BATCH_CSV)
    plan = {
        "backend": "csv",
        "target": str(target.resolve()),
        "source_sha256": digest(BATCH_CSV),
        "edits": [
            {"row": 0, "column": "amount", "old_value": "100", "new_value": "90"},
            {"row": 1, "column": "amount", "old_value": "40", "new_value": "50"},
        ],
    }
    plan_path = folder / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    refused = run(
        folder,
        "approve-batch",
        str(plan_path),
        "--state-root",
        str(state),
        stdin=("0" * 64) + "\n",
    )
    if refused.returncode == 0:
        raise AssertionError("wrong digest was accepted")
    if target.read_bytes() != BATCH_CSV:
        raise AssertionError("refused approval changed the file")
    digest_line = _approval_digest(folder, plan_path, state)
    approved = last_json(
        require_ok(
            run(
                folder,
                "approve-batch",
                str(plan_path),
                "--state-root",
                str(state),
                stdin=digest_line + "\n",
            ),
            "approve",
        )
    )
    if approved["status"] != "approved":
        raise AssertionError(approved)
    applied = last_json(
        require_ok(
            run(folder, "apply-batch", approved["digest"], "--state-root", str(state)),
            "apply-batch",
        )
    )
    if applied["status"] != "applied":
        raise AssertionError(applied)
    with target.open(newline="") as handle:
        rows = {row["id"]: row["amount"] for row in csv.DictReader(handle)}
    if rows != {"A": "90", "B": "50", "C": "1000"}:
        raise AssertionError(rows)
    undone = last_json(
        require_ok(
            run(folder, "undo-batch", approved["digest"], "--state-root", str(state)),
            "undo-batch",
        )
    )
    if undone["status"] != "reverted" or target.read_bytes() != BATCH_CSV:
        raise AssertionError(undone)
    return {"approved": rows, "restored": True}


def journey_quickstart(folder: Path) -> dict[str, Any]:
    dry = require_ok(run(folder, "quickstart"), "quickstart")
    if "declared premise" not in dry:
        raise AssertionError("quickstart did not say a premise is required")
    disaster = last_json(
        require_ok(run(folder, "quickstart", "--disaster-demo", "--json"), "disaster-demo")
    )
    if disaster["applied_proven_fixes"] != 1 or disaster["intercepted_corruptions"] != 3:
        raise AssertionError(disaster)
    if disaster["source_sha256"] == disaster["post_apply_sha256"]:
        raise AssertionError("disaster demo reported a proof without a write")
    if disaster["reverted_sha256"] != disaster["source_sha256"]:
        raise AssertionError("disaster demo did not restore the original bytes")
    return {
        "applied_proven_fixes": disaster["applied_proven_fixes"],
        "intercepted_corruptions": disaster["intercepted_corruptions"],
        "restored": True,
    }


def journey_watch(folder: Path) -> dict[str, Any]:
    source = folder / "watch.csv"
    source.write_bytes(PREMISED_CSV)
    (folder / "watch.yaml").write_text(PREMISED_SCHEMA, encoding="utf-8")
    profile = last_json(
        require_ok(run(folder, "watch", "watch.csv", "--once", "--json"), "watch-profile")
    )
    if source.read_bytes() != PREMISED_CSV:
        raise AssertionError("watch profile changed the file")
    dry = last_json(
        require_ok(
            run(
                folder,
                "watch",
                "watch.csv",
                "--action",
                "repair",
                "--once",
                "--json",
                "--schema",
                "watch.yaml",
            ),
            "watch-dry-run",
        )
    )
    if source.read_bytes() != PREMISED_CSV:
        raise AssertionError("watch dry-run changed the file")
    applied = last_json(
        require_ok(
            run(
                folder,
                "watch",
                "watch.csv",
                "--action",
                "repair",
                "--apply",
                "--once",
                "--json",
                "--schema",
                "watch.yaml",
            ),
            "watch-apply",
        )
    )
    observed = read_rows(source)
    if observed != expected_repaired_rows():
        raise AssertionError(f"watch apply reader saw {observed!r}")
    txn_id = receipt_of(applied).get("txn_id")
    if not txn_id:
        raise AssertionError(f"watch apply left no transaction: {sorted(applied)}")
    require_ok(run(folder, "revert", str(txn_id), "--json"), "watch-revert")
    if source.read_bytes() != PREMISED_CSV:
        raise AssertionError("watch revert did not restore the original bytes")
    return {
        "profile_issues": profile.get("issues_count"),
        "dry_run_wrote": False,
        "applied_city": observed[-1][-1],
        "restored": True,
        "dry_fixes": dry.get("fixes_count"),
    }


def journey_bench(folder: Path) -> dict[str, Any]:
    cache = folder / "bench-cache" / "real_world" / "hospital"
    cache.mkdir(parents=True)
    dirty = cache / "dirty.csv"
    clean = cache / "clean.csv"
    dirty.write_text("id,age,name\n1,30,Alice\n2,N/A,Bob\n", encoding="utf-8")
    clean.write_text("id,age,name\n1,30,Alice\n2,45,Bob\n", encoding="utf-8")
    before = dirty.read_bytes()
    output = folder / "bench.json"
    payload = last_json(
        require_ok(
            run(
                folder,
                "bench",
                "--methods",
                "heuristic",
                "--datasets",
                "hospital",
                "--seeds",
                "1",
                "--cache-root",
                str(folder / "bench-cache"),
                "--no-verify-dataset-hashes",
                "--output-json",
                str(output),
                "--json",
            ),
            "bench",
        )
    )
    if dirty.read_bytes() != before:
        raise AssertionError("bench mutated the cached dirty table")
    if not output.is_file():
        raise AssertionError("bench wrote no report")
    records = payload.get("records") or []
    if len(records) != 1 or records[0].get("status") != "ok":
        raise AssertionError(f"bench report was not one successful record: {records!r}")
    return {
        "records": 1,
        "dirty_unchanged": True,
        "status": "ok",
    }


def journey_attest(folder: Path) -> dict[str, Any]:
    source = folder / "attest.csv"
    source.write_bytes(PREMISED_CSV)
    (folder / "attest.yaml").write_text(PREMISED_SCHEMA, encoding="utf-8")
    applied = last_json(
        require_ok(
            run(folder, "repair", "attest.csv", "--schema", "attest.yaml", "--apply", "--json"),
            "attest-apply",
        )
    )
    (folder / "attestation.json").write_text(
        json.dumps(applied["attestation"]), encoding="utf-8"
    )
    delivered = folder / "delivered.csv"
    delivered.write_bytes(source.read_bytes())
    (folder / "original.csv").write_bytes(PREMISED_CSV)
    good = run(folder, "attest", "verify", "attestation.json", "--data", "delivered.csv", "--json")
    bad = run(folder, "attest", "verify", "attestation.json", "--data", "original.csv", "--json")
    if good.returncode != 0:
        raise AssertionError(
            f"attestation rejected the delivered file\n{good.stdout}\n{good.stderr}"
        )
    if bad.returncode == 0:
        raise AssertionError("attestation accepted the original bytes")
    require_ok(run(folder, "revert", receipt_of(applied)["txn_id"], "--json"), "attest-revert")
    if source.read_bytes() != PREMISED_CSV:
        raise AssertionError("attest revert did not restore the producer file")
    if delivered.read_bytes() == PREMISED_CSV:
        raise AssertionError("delivered copy was not the repaired file")
    return {"accepted_delivered": True, "rejected_original": True}


JOURNEYS = (
    ("identity", journey_identity),
    ("declared_repair", journey_declared_repair),
    ("zero_write", journey_zero_write),
    ("verify_apply", journey_verify_apply),
    ("exact_batch", journey_exact_batch),
    ("quickstart", journey_quickstart),
    ("watch", journey_watch),
    ("bench", journey_bench),
    ("attest", journey_attest),
)


def run_all(*, plant_skip_repair: bool) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, journey in JOURNEYS:
            folder = root / name
            folder.mkdir()
            try:
                if name == "declared_repair":
                    outcome = journey(folder, plant_skip_repair=plant_skip_repair)
                else:
                    outcome = journey(folder)
                results.append({"name": name, "ok": True, "outcome": outcome})
            except Exception as exc:
                failed = True
                results.append({"name": name, "ok": False, "error": str(exc)})
    report: dict[str, Any] = {
        "ok": not failed,
        "plant_skip_repair": plant_skip_repair,
        "journeys": results,
    }
    if plant_skip_repair:
        declared = next(row for row in results if row["name"] == "declared_repair")
        others_ok = all(
            row["ok"] for row in results if row["name"] != "declared_repair"
        )
        report["ok"] = declared["ok"] is False and others_ok
        report["red_check"] = (
            "declared_repair must fail when the write is skipped; "
            "every other journey must still pass"
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--plant",
        choices=("skip-repair",),
        default=None,
        help="Break one journey on purpose and require the checker to go red.",
    )
    args = parser.parse_args(argv)
    report = run_all(plant_skip_repair=args.plant == "skip-repair")
    payload = json.dumps(report, indent=2, sort_keys=True)
    print(payload)
    if args.output is not None:
        args.output.write_text(payload + "\n", encoding="utf-8")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
