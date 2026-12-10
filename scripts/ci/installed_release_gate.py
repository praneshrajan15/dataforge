"""Qualify the DataForge core wheel through its installed CLI and delivered files."""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
from contextlib import chdir
from importlib import metadata
from pathlib import Path
from urllib.parse import unquote, urlsplit

DISTRIBUTION = "dataforge-07"
HISTORICAL = {
    "version": "0.1.3",
    "wheel": "dataforge_07-0.1.3-py3-none-any.whl",
    "sha256": "95b12a1805ed76e94c2ecff246ceaa03dcb2a514e0ebc6e456b6934433ee3dbc",
}
CANDIDATES = ("ubuntu-3.11", "ubuntu-3.12", "windows-3.11", "windows-3.12")
EXPECTED_ROWS = [["invoice_id", "amount"], ["004", "90"], ["4", "1000"]]


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def context(runner: str) -> dict:
    return {
        "commit": os.environ["GITHUB_SHA"],
        "run": os.environ["GITHUB_RUN_ID"],
        "attempt": os.environ["GITHUB_RUN_ATTEMPT"],
        "runner": runner,
    }


def observe_approved_edit(root: Path, *, row: int, old_amount: str) -> dict:
    """Apply one edit using the 0.1.3 approval interface, then independently read the file."""
    from installed_approved_batch import approve, command

    root.mkdir()
    source = root / "invoices.csv"
    state = root / ".dataforge"
    original = b"invoice_id,amount\n004,100\n4,1000\n"
    source.write_bytes(original)
    original_digest = hashlib.sha256(original).hexdigest()
    batch = {
        "backend": "csv",
        "target": str(source),
        "source_sha256": original_digest,
        "edits": [{"row": row, "column": "amount", "old_value": old_amount, "new_value": "90"}],
    }
    with chdir(root):
        digest = approve(batch, state, root)
        applied = command("dataforge", "apply-batch", digest, "--state-root", state)
        with source.open(newline="", encoding="utf-8") as edited:
            rows = list(csv.reader(edited))
        undone = command("dataforge", "undo-batch", digest, "--state-root", state)
    restored = source.read_bytes()
    return {
        "apply_exit": applied.returncode,
        "rows": rows,
        "undo_exit": undone.returncode,
        "original_sha256": original_digest,
        "restored_exact": restored == original,
        "restored_sha256": hashlib.sha256(restored).hexdigest(),
    }


def capture(directory: Path, runner: str) -> None:
    if sys.prefix == sys.base_prefix:
        raise ValueError("Use a fresh virtual environment")
    for variable in ("PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE"):
        os.environ.pop(variable, None)
    directory = directory.resolve()
    with tempfile.TemporaryDirectory(prefix="dataforge-gate-") as workspace:
        root = Path(workspace).resolve()
        command = Path(sysconfig.get_path("scripts")) / (
            "dataforge.exe" if os.name == "nt" else "dataforge"
        )
        started = time.monotonic()
        result = subprocess.run(
            [command, "--version"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        import dataforge

        import_file = Path(dataforge.__file__).resolve()
        if not import_file.is_relative_to(Path(sysconfig.get_path("purelib")).resolve()):
            raise ValueError(f"Import escaped the virtual environment: {import_file}")

        receipt = {
            "context": context(runner),
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "distribution_version": metadata.version(DISTRIBUTION),
            "runtime_version": dataforge.__version__,
            "cli": {
                "exit": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            },
            "version_seconds": round(time.monotonic() - started, 3),
        }
        if runner != "historical":
            # Isolated Python excludes the checkout. Add only the probe directory.
            sys.path.append(str(Path(__file__).resolve().parent))
            from installed_csv_delivery import check_attestation

            try:
                check_attestation(root, root / "delivery")
                shutil.copytree(root / "delivery", directory / "delivery")
                receipt["keyed"] = observe_approved_edit(root / "keyed", row=0, old_amount="100")
                receipt["wrong_invoice_control"] = observe_approved_edit(
                    root / "wrong-invoice", row=1, old_amount="1000"
                )
            finally:
                receipt["probe_seconds"] = round(time.monotonic() - started, 3)
                write_json(directory / "receipt.json", receipt)
        else:
            write_json(directory / "receipt.json", receipt)


def install_identity(report: dict, *, pypi: bool = False) -> dict:
    (installed,) = [
        entry
        for entry in report["install"]
        if entry["metadata"]["name"].lower().replace("_", "-") == DISTRIBUTION
    ]
    origin = installed["download_info"]
    url = urlsplit(origin["url"])
    if pypi:
        if url.scheme != "https" or url.hostname != "files.pythonhosted.org":
            raise ValueError(f"Expected a PyPI wheel, received {url.geturl()}")
    elif url.scheme != "file" or origin.get("dir_info") is not None:
        raise ValueError("The pip report must identify a local wheel install")
    return {
        "version": installed["metadata"]["version"],
        "wheel": Path(unquote(url.path)).name,
        "sha256": origin["archive_info"]["hashes"]["sha256"],
    }


def version_errors(observed: dict, version: str) -> list[str]:
    errors = []
    for field in ("distribution_version", "runtime_version"):
        if observed[field] != version:
            errors.append(field)
    if observed["cli"]["exit"] != 0 or observed["cli"]["stdout"] != f"dataforge {version}\n":
        errors.append("cli_version")
    return errors


def outcome_errors(observed: dict, version: str) -> list[str]:
    errors = version_errors(observed, version)
    if observed["attestation_version"] != version:
        errors.append("attestation_version")
    keyed = observed["keyed"]
    if keyed["apply_exit"] != 0 or keyed["rows"] != EXPECTED_ROWS:
        errors.append("keyed_rows")
    if (
        keyed["undo_exit"] != 0
        or not keyed["restored_exact"]
        or keyed["restored_sha256"] != keyed["original_sha256"]
    ):
        errors.append("rollback")
    return errors


def candidate_errors(observed: dict, target: dict, runner: str) -> list[str]:
    try:
        errors = []
        if observed["context"] != context(runner):
            errors.append("receipt_context")
        platform, python = runner.split("-")
        expected_platform = "win32" if platform == "windows" else "linux"
        if observed["platform"] != expected_platform or not observed["python"].startswith(
            python + "."
        ):
            errors.append("runner")
        if observed["install"] != target:
            errors.append("installed_wheel")
        return errors + outcome_errors(observed, target["version"])
    except (KeyError, TypeError):
        return ["incomplete_evidence"]


def load_observation(directory: Path, *, candidate: bool, pypi: bool = False) -> dict:
    observed = read_json(directory / "receipt.json")
    observed["install"] = install_identity(read_json(directory / "install.json"), pypi=pypi)
    if candidate:
        attestation = read_json(directory / "delivery" / "attestation.json")
        observed["attestation_version"] = attestation["predicate"]["tool"]["version"]
        observed["delivered_table_sha256"] = hashlib.sha256(
            (directory / "delivery" / "table.csv").read_bytes()
        ).hexdigest()
        (subject,) = attestation["subject"]
        if subject["digest"]["sha256"] != observed["delivered_table_sha256"]:
            raise ValueError("Delivered table does not match its attestation subject")
    else:
        legacy = read_json(directory / "legacy-smoke.json")
        (version_step,) = [step for step in legacy["steps"] if step["name"] == "version"]
        observed["legacy_smoke"] = {
            "ok": legacy["ok"],
            "cli_exit": version_step["returncode"],
            "cli_stdout": version_step["stdout_tail"],
        }
    return observed


def controls(healthy: dict, target: dict, runner: str) -> dict:
    stale_version = "0.1.3" if target["version"] == "0.1.2" else "0.1.2"

    def stale_cli(observed):
        observed["cli"]["stdout"] = f"dataforge {stale_version}\n"

    def substituted_wheel(observed):
        observed["install"]["sha256"] = HISTORICAL["sha256"]

    def stale_attestation(observed):
        observed["attestation_version"] = stale_version

    def wrong_invoice(observed):
        observed["keyed"] = observed["wrong_invoice_control"]

    def missing_attestation(observed):
        del observed["attestation_version"]

    def prior_attempt(observed):
        observed["context"]["attempt"] = str(int(observed["context"]["attempt"]) - 1)

    cases = (
        ("stale_cli", stale_cli, ["cli_version"]),
        ("same_version_other_wheel", substituted_wheel, ["installed_wheel"]),
        ("stale_attestation", stale_attestation, ["attestation_version"]),
        ("wrong_invoice", wrong_invoice, ["keyed_rows"]),
        ("missing_attestation", missing_attestation, ["incomplete_evidence"]),
        ("prior_attempt", prior_attempt, ["receipt_context"]),
    )
    results = {}
    for name, change, expected in cases:
        observed = copy.deepcopy(healthy)
        change(observed)
        errors = candidate_errors(observed, target, runner)
        if name == "wrong_invoice" and observed["keyed"]["rows"] != [
            ["invoice_id", "amount"],
            ["004", "100"],
            ["4", "90"],
        ]:
            errors.append("invalid_control")
        try:
            candidate_pass = not outcome_errors(observed, observed["distribution_version"])
        except (KeyError, TypeError):
            candidate_pass = False
        results[name] = {
            "expected": expected,
            "observed": errors,
            "exit_status_only_would_pass": observed["cli"]["exit"] == 0,
            "version_and_outcome_assertions_would_pass": candidate_pass,
            "ok": errors == expected,
        }
    return results


def qualify(directory: Path, target: dict, output: Path) -> bool:
    report = {"target": target, "context": context("verdict"), "cases": {}}
    for runner in ("historical", *CANDIDATES):
        candidate = runner != "historical"
        result = {"ok": False}
        report["cases"][runner] = result
        try:
            observed = load_observation(directory / runner, candidate=candidate)
            result["observation"] = observed
            if candidate:
                errors = candidate_errors(observed, target, runner)
                result["errors"] = errors
                if not errors:
                    result["controls"] = controls(observed, target, runner)
                    result["ok"] = all(control["ok"] for control in result["controls"].values())
            else:
                errors = version_errors(observed, HISTORICAL["version"])
                result["errors"] = errors
                result["exit_status_only_would_pass"] = observed["cli"]["exit"] == 0
                result["ok"] = (
                    observed["context"] == context(runner)
                    and observed["install"] == HISTORICAL
                    and result["exit_status_only_would_pass"]
                    and observed["legacy_smoke"]
                    == {
                        "ok": True,
                        "cli_exit": 0,
                        "cli_stdout": observed["cli"]["stdout"],
                    }
                    and errors == ["runtime_version", "cli_version"]
                    and observed["cli"]["stdout"] == "dataforge 0.1.2\n"
                    and observed["runtime_version"] == "0.1.2"
                )
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
            result["errors"] = ["incomplete_evidence"]
            result["diagnostic"] = str(exc)
        print(f"{runner}: {'passed' if result['ok'] else 'failed'}")
    report["ok"] = all(case["ok"] for case in report["cases"].values())
    write_json(output, report)
    return report["ok"]


def verify_pypi(directory: Path, target: dict, output: Path) -> bool:
    """Reopen evidence from a fresh installation of the uploaded wheel."""
    report = {"target": target}
    try:
        observed = load_observation(directory, candidate=True, pypi=True)
        report["observation"] = observed
        report["errors"] = candidate_errors(observed, target, "ubuntu-3.12")
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        report["errors"] = ["incomplete_evidence"]
        report["diagnostic"] = str(exc)
    report["ok"] = not report["errors"]
    write_json(output, report)
    print(json.dumps(report, indent=2))
    return report["ok"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    observe = commands.add_parser("capture")
    observe.add_argument("directory", type=Path)
    observe.add_argument("runner", choices=("historical", *CANDIDATES))
    for name in ("qualify", "verify-pypi"):
        judge = commands.add_parser(name)
        judge.add_argument("directory", type=Path)
        judge.add_argument("output", type=Path)
        judge.add_argument("--version", required=True)
        judge.add_argument("--wheel", required=True)
        judge.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if args.command == "capture":
        capture(args.directory, args.runner)
        return 0
    target = {"version": args.version, "wheel": args.wheel, "sha256": args.sha256}
    check = qualify if args.command == "qualify" else verify_pypi
    return 0 if check(args.directory, target, args.output) else 1


if __name__ == "__main__":
    raise SystemExit(main())
