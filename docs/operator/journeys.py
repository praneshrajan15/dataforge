"""Run every installed DataForge journey and report pass or fail.

Install the core wheel, then from a matching checkout:

    python -I docs/operator/journeys.py

The script uses the ``dataforge`` console script next to the current interpreter.
It never takes a source path or credentials. Each journey reads the CSV, JSON
report, or restored bytes a person would actually keep. A command that exits 0
without changing or preserving those bytes is a failure.

MCP and dbt journeys run only when those consoles are installed. ``--with-mcp``
and ``--with-dbt`` require them.

``--plant skip-repair`` is the declared-repair red check. ``--plant-all`` runs
every planted fault. Each planted run must make its own journey fail while
every other journey still passes.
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
VERIFY_CSV = b"id,score\n1,10\n2,20\n3,30\n"
VERIFY_SCHEMA = '{"columns": {"id": "str", "score": "float"}}\n'
INTERRUPT_CSV = b"id,score\n01,10\n02,20\n03,30\n"
PLANTS = (
    "skip-repair",
    "stale-apply",
    "skip-undo",
    "clobber-recovery",
    "mcp-escape",
)
PLANT_JOURNEY = {
    "skip-repair": "declared_repair",
    "stale-apply": "verify_apply",
    "skip-undo": "exact_batch",
    "clobber-recovery": "interrupted_write",
    "mcp-escape": "mcp_batch",
}
INTERRUPT_CODE = r"""
import os
import sys
from pathlib import Path

import dataforge.engine.repair as repair
from dataforge.detectors.base import Schema
from dataforge.engine.repair import ExternalFix, VerifyAndApplyRequest, verify_and_apply

path = Path(sys.argv[1])
write = repair._atomic_write_bytes
append = repair.append_applied_event

def save(target, payload):
    write(target, payload)
    os._exit(88)

def record(log, *args, **kwargs):
    append(log, *args, **kwargs)
    os._exit(88)

repair._atomic_write_bytes = save
repair.append_applied_event = record
verify_and_apply(
    VerifyAndApplyRequest(
        source_path=path,
        mode="apply",
        confirm_escalations=True,
        schema=Schema(columns={"id": "str", "score": "float"}),
        fixes=[ExternalFix(row=0, column="score", new_value="15")],
    )
)
"""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def script_path(name: str) -> Path | None:
    exe = f"{name}.exe" if os.name == "nt" else name
    candidate = Path(sys.executable).with_name(exe)
    if candidate.exists():
        return candidate
    found = shutil.which(name)
    return Path(found) if found else None


def cli_path() -> Path:
    found = script_path("dataforge")
    if found is None:
        raise SystemExit("Installed DataForge CLI is missing")
    return found


def run(
    folder: Path,
    *arguments: str,
    stdin: str | None = None,
    timeout: int = 90,
    command: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(command or cli_path()), *arguments],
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


def observe(folder: Path, name: str, source: Path) -> None:
    target = folder / f"{name}.observed"
    if source.is_file():
        target.write_bytes(source.read_bytes())


def journey_identity(folder: Path, plant: str | None) -> dict[str, Any]:
    version = require_ok(run(folder, "--version"), "version").strip()
    if not version.startswith("dataforge "):
        raise AssertionError(f"unexpected version output: {version!r}")
    return {"version": version}


def journey_declared_repair(folder: Path, plant: str | None) -> dict[str, Any]:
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
    if plant == "skip-repair":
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
    observe(folder, "declared_repair", source)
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


def journey_zero_write(folder: Path, plant: str | None) -> dict[str, Any]:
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
    observe(folder, "zero_write", source)
    return {
        "bytes_unchanged": True,
        "returncode": result.returncode,
        "next_actions": next_actions,
    }


def journey_verify_apply(folder: Path, plant: str | None) -> dict[str, Any]:
    stale = folder / "stale.csv"
    stale.write_bytes(VERIFY_CSV)
    stale_fixes = folder / "stale.json"
    if plant == "stale-apply":
        stale_fixes.write_text(
            json.dumps([{"row": 0, "column": "score", "new_value": "15"}]),
            encoding="utf-8",
        )
        (folder / "stale-schema.json").write_text(VERIFY_SCHEMA, encoding="utf-8")
        run(
            folder,
            "verify-apply",
            "stale.csv",
            "--fixes",
            "stale.json",
            "--schema",
            "stale-schema.json",
            "--apply",
            "--confirm-escalations",
            "--json",
        )
        if stale.read_bytes() == VERIFY_CSV:
            raise AssertionError("planted stale apply: file stayed unchanged")
        raise AssertionError("planted stale apply wrote the file")
    stale_fixes.write_text(
        json.dumps(
            [{"row": 0, "column": "score", "expected_old_value": "99", "new_value": "15"}]
        ),
        encoding="utf-8",
    )
    held = run(
        folder,
        "verify-apply",
        "stale.csv",
        "--fixes",
        "stale.json",
        "--apply",
        "--json",
    )
    if stale.read_bytes() != VERIFY_CSV:
        raise AssertionError("stale expected_old_value still changed the file")
    source = folder / "scores.csv"
    source.write_bytes(VERIFY_CSV)
    (folder / "scores.json").write_text(VERIFY_SCHEMA, encoding="utf-8")
    (folder / "fixes.json").write_text(
        json.dumps([{"row": 0, "column": "score", "new_value": "15"}]),
        encoding="utf-8",
    )
    preview_result = run(
        folder,
        "verify-apply",
        "scores.csv",
        "--fixes",
        "fixes.json",
        "--schema",
        "scores.json",
        "--dry-run",
        "--confirm-escalations",
        "--json",
    )
    if preview_result.returncode not in (0, 1) or not preview_result.stdout.strip():
        raise AssertionError(
            "verify-preview exit "
            f"{preview_result.returncode}\n{preview_result.stdout}\n{preview_result.stderr}"
        )
    preview = last_json(preview_result.stdout)
    if source.read_bytes() != VERIFY_CSV or receipt_of(preview).get("applied"):
        raise AssertionError("verify-apply preview changed the file or claimed a write")
    applied = last_json(
        require_ok(
            run(
                folder,
                "verify-apply",
                "scores.csv",
                "--fixes",
                "fixes.json",
                "--schema",
                "scores.json",
                "--apply",
                "--confirm-escalations",
                "--json",
            ),
            "verify-apply",
        )
    )
    observed = read_rows(source)
    if not receipt_of(applied).get("applied"):
        raise AssertionError("eligible verify-apply reported no write")
    if observed[1] != ["1", "15"] or observed[2:] != [["2", "20"], ["3", "30"]]:
        raise AssertionError(f"verify-apply reader saw {observed!r}")
    observe(folder, "verify_apply", source)
    txn_id = receipt_of(applied)["txn_id"]
    require_ok(run(folder, "revert", str(txn_id), "--json"), "verify-revert")
    if source.read_bytes() != VERIFY_CSV:
        raise AssertionError("verify-apply revert did not restore the original bytes")
    return {
        "stale_held": True,
        "stale_returncode": held.returncode,
        "applied": observed[1],
        "restored": True,
    }


def journey_interrupted_write(folder: Path, plant: str | None) -> dict[str, Any]:
    source = folder / "interrupt.csv"
    source.write_bytes(INTERRUPT_CSV)
    interrupted = subprocess.run(
        [sys.executable, "-c", INTERRUPT_CODE, str(source)],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if interrupted.returncode != 88:
        raise AssertionError(
            "interrupted write did not stop at the planted process loss\n"
            f"{interrupted.stdout}\n{interrupted.stderr}"
        )
    logs = list((folder / ".dataforge" / "transactions").glob("*.jsonl"))
    pending = list((folder / ".dataforge" / "locks").glob("*.pending"))
    if len(logs) != 1 or len(pending) != 1:
        raise AssertionError("interrupted write left no journal or pending marker")
    observed = source.read_bytes()
    later = observed + b"04,90\n"
    source.write_bytes(later)
    audit = run(folder, "audit", logs[0].stem, "--recovery", "--json")
    if audit.returncode != 2:
        raise AssertionError(
            f"recovery audit exit {audit.returncode}, expected 2\n{audit.stdout}\n{audit.stderr}"
        )
    info = last_json(audit.stdout)["recovery"]
    if info.get("state") != "unconfirmed" or info.get("observed") != "diverged":
        raise AssertionError(info)
    if plant == "clobber-recovery":
        run(folder, "revert", logs[0].stem, "--json")
        if source.read_bytes() != later:
            raise AssertionError("planted recovery overwrite changed the later edit")
        raise AssertionError("planted recovery overwrite left the later edit in place")
    refused = run(folder, "revert", logs[0].stem, "--json")
    if refused.returncode == 0:
        raise AssertionError("revert clobbered or accepted an interrupted later edit")
    if source.read_bytes() != later:
        raise AssertionError("recovery overwrote a later independent edit")
    observe(folder, "interrupted_write", source)
    return {
        "unconfirmed": True,
        "observed": "diverged",
        "later_edit_preserved": True,
    }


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


def journey_exact_batch(folder: Path, plant: str | None) -> dict[str, Any]:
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
    observe(folder, "exact_batch", target)
    if plant == "skip-undo":
        if target.read_bytes() != BATCH_CSV:
            raise AssertionError("planted skip-undo: original bytes were not restored")
        return {"planted": True}
    undone = last_json(
        require_ok(
            run(folder, "undo-batch", approved["digest"], "--state-root", str(state)),
            "undo-batch",
        )
    )
    if undone["status"] != "reverted" or target.read_bytes() != BATCH_CSV:
        raise AssertionError(undone)
    return {"approved": rows, "restored": True}


class McpClient:
    def __init__(self, command: Path, arguments: list[str], folder: Path) -> None:
        self.proc = subprocess.Popen(
            [str(command), *arguments],
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.next_id = 1

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.kill()
        self.proc.wait(timeout=10)

    def _send(self, payload: dict[str, Any]) -> None:
        if self.proc.stdin is None:
            raise AssertionError("MCP stdin closed")
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def _recv(self) -> dict[str, Any]:
        if self.proc.stdout is None:
            raise AssertionError("MCP stdout closed")
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise AssertionError(f"MCP server closed\n{err}")
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise AssertionError(payload)
        return payload

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        ident = self.next_id
        self.next_id += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": ident, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        while True:
            payload = self._recv()
            if payload.get("id") == ident:
                if "error" in payload:
                    raise AssertionError(payload["error"])
                result = payload.get("result")
                if not isinstance(result, dict):
                    raise AssertionError(payload)
                return result

    def notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        if result.get("structuredContent") and isinstance(result["structuredContent"], dict):
            return result["structuredContent"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and "text" in content[0]:
            payload = json.loads(content[0]["text"])
            if isinstance(payload, dict):
                return payload
        raise AssertionError(result)


def journey_mcp_batch(folder: Path, plant: str | None) -> dict[str, Any]:
    mcp = script_path("dataforge-mcp")
    if mcp is None:
        raise AssertionError("MCP console is missing")
    tables = folder / "tables"
    state = folder / "owner"
    tables.mkdir()
    target = tables / "invoices.csv"
    outside = folder / "outside.csv"
    target.write_bytes(BATCH_CSV)
    outside.write_bytes(BATCH_CSV)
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
            "mcp-approve",
        )
    )
    client = McpClient(
        mcp,
        ["serve", "--approval-root", str(state), "--allowed-root", str(tables)],
        folder,
    )
    try:
        client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "journeys", "version": "0"},
            },
        )
        client.notify("notifications/initialized")
        held = client.call_tool(
            "dataforge_apply_approved_batch",
            {"path": str(outside), "digest": approved["digest"]},
        )
        if plant == "mcp-escape":
            if outside.read_bytes() == BATCH_CSV:
                raise AssertionError("planted MCP escape: outside file stayed unchanged")
            raise AssertionError("planted MCP escape wrote the outside file")
        if held.get("status") != "held" or outside.read_bytes() != BATCH_CSV:
            raise AssertionError(held)
        applied = client.call_tool(
            "dataforge_apply_approved_batch",
            {"path": str(target), "digest": approved["digest"]},
        )
        if applied.get("status") != "applied":
            raise AssertionError(applied)
    finally:
        client.close()
    with target.open(newline="") as handle:
        rows = {row["id"]: row["amount"] for row in csv.DictReader(handle)}
    if rows != {"A": "90", "B": "50", "C": "1000"}:
        raise AssertionError(rows)
    observe(folder, "mcp_batch", target)
    undone = last_json(
        require_ok(
            run(folder, "undo-batch", approved["digest"], "--state-root", str(state)),
            "mcp-undo",
        )
    )
    if undone["status"] != "reverted" or target.read_bytes() != BATCH_CSV:
        raise AssertionError(undone)
    return {"held_outside": True, "approved": rows, "restored": True}


def _duckdb_rows(database: Path) -> list[tuple[str, str]]:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import duckdb, json, sys\n"
                "con = duckdb.connect(sys.argv[1], read_only=True)\n"
                "rows = con.execute("
                "'SELECT id, CAST(amount AS VARCHAR) FROM invoices ORDER BY id'"
                ").fetchall()\n"
                "print(json.dumps(rows))\n"
            ),
            str(database),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"duckdb reader failed\n{result.stdout}\n{result.stderr}")
    rows = json.loads(result.stdout)
    return [(str(row[0]), str(row[1])) for row in rows]


def journey_dbt_batch(folder: Path, plant: str | None) -> dict[str, Any]:
    dbt = script_path("dataforge-dbt")
    if dbt is None:
        raise AssertionError("dbt console is missing")
    database = folder / "state.duckdb"
    created = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import duckdb, sys\n"
                "con = duckdb.connect(sys.argv[1])\n"
                "con.execute("
                "'CREATE TABLE invoices (id VARCHAR PRIMARY KEY, amount INTEGER)')\n"
                "con.execute("
                "\"INSERT INTO invoices VALUES ('A', 100), ('B', 40), ('C', 1000)\")\n"
            ),
            str(database),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if created.returncode != 0:
        raise AssertionError(f"duckdb create failed\n{created.stdout}\n{created.stderr}")
    profiles = folder / "profiles.yml"
    profiles.write_text(
        "fixture:\n  target: dev\n  outputs:\n    dev:\n      type: duckdb\n"
        f"      path: {json.dumps(str(database))}\n",
        encoding="utf-8",
    )
    state = folder / "owner"
    plan = {
        "target": str(database),
        "backend": "duckdb",
        "relation": "main.invoices",
        "edits": [
            {
                "key_column": "id",
                "key_value": key,
                "column": "amount",
                "old_value": old,
                "new_value": new,
            }
            for key, old, new in (("A", "100", "90"), ("B", "40", "50"))
        ],
    }
    plan_path = folder / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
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
            "dbt-approve",
        )
    )
    applied = last_json(
        require_ok(
            run(
                folder,
                "apply-batch",
                approved["digest"],
                "--relation",
                "main.invoices",
                "--profiles-path",
                str(profiles),
                "--profile-name",
                "fixture",
                "--state-root",
                str(state),
                command=dbt,
            ),
            "dbt-apply",
        )
    )
    if applied.get("status") != "applied":
        raise AssertionError(applied)
    rows = _duckdb_rows(database)
    if rows != [("A", "90"), ("B", "50"), ("C", "1000")]:
        raise AssertionError(rows)
    (folder / "dbt_batch.observed").write_text(json.dumps(rows), encoding="utf-8")
    undone = last_json(
        require_ok(
            run(
                folder,
                "undo-batch",
                approved["digest"],
                "--state-root",
                str(state),
            ),
            "dbt-undo",
        )
    )
    restored = _duckdb_rows(database)
    if undone.get("status") != "reverted" or restored != [
        ("A", "100"),
        ("B", "40"),
        ("C", "1000"),
    ]:
        raise AssertionError({"undo": undone, "rows": restored})
    return {"approved": rows, "restored": True}


def journey_quickstart(folder: Path, plant: str | None) -> dict[str, Any]:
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


def journey_watch(folder: Path, plant: str | None) -> dict[str, Any]:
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
    observe(folder, "watch", source)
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


def journey_bench(folder: Path, plant: str | None) -> dict[str, Any]:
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
    observe(folder, "bench", output)
    return {
        "records": 1,
        "dirty_unchanged": True,
        "status": "ok",
    }


def journey_attest(folder: Path, plant: str | None) -> dict[str, Any]:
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
    observe(folder, "attest", delivered)
    require_ok(run(folder, "revert", receipt_of(applied)["txn_id"], "--json"), "attest-revert")
    if source.read_bytes() != PREMISED_CSV:
        raise AssertionError("attest revert did not restore the producer file")
    if delivered.read_bytes() == PREMISED_CSV:
        raise AssertionError("delivered copy was not the repaired file")
    return {"accepted_delivered": True, "rejected_original": True}


def selected_journeys(*, with_mcp: bool, with_dbt: bool) -> list[tuple[str, Any]]:
    journeys: list[tuple[str, Any]] = [
        ("identity", journey_identity),
        ("declared_repair", journey_declared_repair),
        ("zero_write", journey_zero_write),
        ("verify_apply", journey_verify_apply),
        ("interrupted_write", journey_interrupted_write),
        ("exact_batch", journey_exact_batch),
        ("quickstart", journey_quickstart),
        ("watch", journey_watch),
        ("bench", journey_bench),
        ("attest", journey_attest),
    ]
    if with_mcp or script_path("dataforge-mcp") is not None:
        journeys.append(("mcp_batch", journey_mcp_batch))
    if with_dbt or script_path("dataforge-dbt") is not None:
        journeys.append(("dbt_batch", journey_dbt_batch))
    if with_mcp and script_path("dataforge-mcp") is None:
        raise SystemExit("MCP console is required but missing")
    if with_dbt and script_path("dataforge-dbt") is None:
        raise SystemExit("dbt console is required but missing")
    return journeys


def run_all(
    *,
    plant: str | None,
    with_mcp: bool,
    with_dbt: bool,
    observe_dir: Path | None,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, journey in selected_journeys(with_mcp=with_mcp, with_dbt=with_dbt):
            folder = root / name
            folder.mkdir()
            try:
                outcome = journey(folder, plant)
                results.append({"name": name, "ok": True, "outcome": outcome})
            except Exception as exc:
                failed = True
                results.append({"name": name, "ok": False, "error": str(exc)})
            if observe_dir is not None:
                dest = observe_dir / name
                dest.mkdir(parents=True, exist_ok=True)
                for item in folder.glob("*.observed"):
                    shutil.copy2(item, dest / item.name)
        report: dict[str, Any] = {
            "ok": not failed,
            "plant": plant,
            "journeys": results,
        }
        if plant:
            target = PLANT_JOURNEY[plant]
            planted = next((row for row in results if row["name"] == target), None)
            if planted is None:
                report["ok"] = False
                report["red_check"] = f"{target} did not run"
            else:
                others_ok = all(row["ok"] for row in results if row["name"] != target)
                report["ok"] = planted["ok"] is False and others_ok
                report["red_check"] = (
                    f"{target} must fail under {plant}; every other journey must still pass"
                )
        if observe_dir is not None:
            report["observe_dir"] = str(observe_dir)
        return report


def run_plants(
    *,
    with_mcp: bool,
    with_dbt: bool,
    observe_dir: Path | None,
) -> dict[str, Any]:
    plants = [
        name
        for name in PLANTS
        if name != "mcp-escape" or with_mcp or script_path("dataforge-mcp")
    ]
    reports = [
        run_all(
            plant=name,
            with_mcp=with_mcp,
            with_dbt=with_dbt,
            observe_dir=(observe_dir / name) if observe_dir is not None else None,
        )
        for name in plants
    ]
    return {
        "ok": all(report["ok"] for report in reports),
        "plant_all": True,
        "plants": reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--observe-dir", type=Path, default=None)
    parser.add_argument("--with-mcp", action="store_true")
    parser.add_argument("--with-dbt", action="store_true")
    parser.add_argument(
        "--plant",
        choices=PLANTS,
        default=None,
        help="Break one journey on purpose and require the checker to go red.",
    )
    parser.add_argument(
        "--plant-all",
        action="store_true",
        help="Run every planted fault and require each checker to go red.",
    )
    args = parser.parse_args(argv)
    if args.observe_dir is not None:
        args.observe_dir.mkdir(parents=True, exist_ok=True)
    if args.plant_all:
        report = run_plants(
            with_mcp=args.with_mcp,
            with_dbt=args.with_dbt,
            observe_dir=args.observe_dir,
        )
    else:
        report = run_all(
            plant=args.plant,
            with_mcp=args.with_mcp,
            with_dbt=args.with_dbt,
            observe_dir=args.observe_dir,
        )
    payload = json.dumps(report, indent=2, sort_keys=True)
    print(payload)
    if args.output is not None:
        args.output.write_text(payload + "\n", encoding="utf-8")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
