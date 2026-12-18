"""Installed, synthetic exercise. Never pass a source path or credentials."""
import csv
import hashlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def invoke(folder, *arguments):
    executable = Path(sys.executable).with_name("dataforge")
    result = subprocess.run([executable, *arguments, "--json"], cwd=folder, check=True,
                            capture_output=True, text=True, timeout=45)
    return json.loads(result.stdout)


def exercise(folder):
    source = folder / "sites.csv"
    header = b"id,state,city\n"
    rows = b"".join(f"{i},MA,boston\n".encode() for i in range(1, 10))
    original = header + rows + b"10,MA,bostonn\n"
    source.write_bytes(original)
    (folder / "sites.yaml").write_text(
        "columns: {id: string, state: string, city: string}\n"
        "functional_dependencies:\n  - determinant: [state]\n    dependent: city\n"
    )
    # This disposable population uses one approved city for its sole state.
    args = ("repair", "sites.csv", "--schema", "sites.yaml")
    preview = invoke(folder, *args, "--dry-run")
    assert source.read_bytes() == original and not preview["receipt"]["applied"]
    result = invoke(folder, *args, "--apply")
    receipt = result["receipt"]
    assert receipt["applied"]
    observed = source.read_bytes()
    with source.open(newline="") as reader:
        actual = list(csv.reader(reader, strict=True))
    expected = list(csv.reader(io.StringIO(original.decode())))
    expected[-1][-1] = "boston"
    assert expected == actual and hashlib.sha256(observed).hexdigest() == receipt["post_sha256"]
    audit = invoke(folder, "audit", receipt["txn_id"], "--recovery")
    assert audit["verdict"] == "verified" and audit["recovery"]["state"] == "no_pending_record"
    undo = invoke(folder, "revert", receipt["txn_id"])
    assert undo["ok"] and source.read_bytes() == original
    print("WALKTHROUGH", json.dumps({"original": hashlib.sha256(original).hexdigest(),
          "verified": receipt["post_sha256"], "corrected": actual[-1],
          "unchanged_rows": len(actual)-2, "recovered": undo["restored_source_sha256"]},
          sort_keys=True))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled.")
    with tempfile.TemporaryDirectory() as directory:
        exercise(Path(directory))
