"""Verify the collected population and publish only synthetic observations in the job log."""

import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

from oracle import CASES, MODES, verify_collection


def check() -> None:
    """Reconcile the independent scenario list against both test and output populations."""
    folder = Path(os.environ["RESULTS"])
    names = []
    for report in ("judge", "control", "schedule"):
        for item in ET.parse(folder / f"{report}.xml").iter("testcase"):
            assert not any(item.find(tag) is not None for tag in ("skipped", "error", "failure"))
            names.append(item.attrib["name"])
    expected = {"test_oracle", "test_early_check"}
    files = {"early-check-plain"}
    for mode in MODES:
        for case in CASES:
            expected.add(f"test_schedule[{case}-{mode}]")
            suffixes = ("-after", "-before") if case.startswith("unknown") else ("",)
            files.update(f"{case}{suffix}-{mode}" for suffix in suffixes)
    verify_collection(names, expected)
    verify_collection([p.stem for p in folder.glob("*.json")], files)
    for item_id in sorted(files):
        record = json.loads((folder / f"{item_id}.json").read_text())
        assert item_id == record["case"] + "-" + record["mode"]
        reads = [r[4] for r in record["trace"] if r[2] == "staff_reader" and isinstance(r[4], dict)]
        assert len(reads) >= 2 and all(r["login"] == "staff_reader" for r in reads)
        assert "history" in reads[-1]
        if record["case"] != "early-check":
            assert record["trace"][-2][3] == "refresh"
            assert not record["trace"][-2][4]
            assert reads[-1] == reads[-2]
        print("OBSERVATION " + json.dumps(record, separators=(",", ":")))
    print(f"Verified {len(names)} exact tests and {len(files)} complete synthetic records")


if __name__ == "__main__":
    check()
