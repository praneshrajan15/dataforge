"""Read back what an installed CLI delivers to an independent recipient."""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "dataforge" / "fixtures"


def cli(directory: Path, *args: str, expected: int = 0, expected_diagnostic: str = "") -> str:
    executable = shutil.which("dataforge", path=str(Path(sys.executable).parent))
    assert executable is not None, "Installed DataForge CLI is missing"
    result = subprocess.run(
        [executable, *args], cwd=directory, capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == expected, (args, result.returncode, result.stdout, result.stderr)
    if expected_diagnostic:
        assert expected_diagnostic in result.stderr, result.stderr
    else:
        assert not result.stderr, result.stderr
    return result.stdout


def check_attestation(workspace: Path, evidence: Path) -> None:
    producer = workspace / "producer"
    producer.mkdir()
    evidence.mkdir()
    source = "premised_fd_10rows.csv"
    schema = "premised_fd_10rows.schema.yaml"
    for name in (source, schema):
        shutil.copyfile(FIXTURES / name, producer / name)
    original = (producer / source).read_bytes()
    result = json.loads(cli(producer, "repair", source, "--schema", schema, "--apply", "--json"))
    edited = (producer / source).read_bytes()
    rows = list(csv.reader(io.StringIO(edited.decode("utf-8"))))
    expected = list(csv.reader(io.StringIO(original.decode("utf-8"))))
    assert expected[-1] == ["10", "MA", "bostonn"], expected
    expected[-1][-1] = "boston"
    assert rows == expected, rows
    (evidence / "table.csv").write_bytes(edited)
    (evidence / "attestation.json").write_text(json.dumps(result["attestation"]), encoding="utf-8")
    (evidence / "mismatched.csv").write_bytes(original)

    for table, code, diagnostic in (
        ("table.csv", 0, "Attestation verified"),
        ("mismatched.csv", 1, "Attestation REJECTED"),
    ):
        output = cli(
            evidence,
            "attest",
            "verify",
            "attestation.json",
            "--data",
            table,
            "--json",
            expected=code,
            expected_diagnostic=diagnostic,
        )
        verdict, _ = json.JSONDecoder().raw_decode(output)
        assert verdict["ok"] is (code == 0), verdict
    txn_id = result["receipt"]["txn_id"]
    cli(producer, "revert", txn_id, "--search-root", ".", "--json")
    assert (producer / source).read_bytes() == original
    assert (evidence / "table.csv").read_bytes() == edited
    print("Attestation delivery: Python accepted the delivered file and rejected the original")
