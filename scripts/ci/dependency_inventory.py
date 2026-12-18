"""Inspect all locked distributions plus explicitly acquired environment inventories."""

import concurrent.futures
import json
import re
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

QUARANTINED = {"transformers", "accelerate", "peft", "trl", "bitsandbytes"}


def metadata(pair: tuple[str, str]) -> dict[str, object]:
    name, version = pair
    if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(r"[\w.+!-]+", version):
        raise ValueError(pair)
    for attempt in range(3):
        try:
            url = f"https://pypi.org/pypi/{name}/{version}/json"
            with urllib.request.urlopen(url, timeout=20) as response:
                data = json.load(response)
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    if data["info"]["yanked"] or not data["urls"]:
        raise ValueError(f"Unavailable release {pair}")
    notices = [v["id"] for v in data["vulnerabilities"] if not v.get("withdrawn")]
    return {"package": name, "version": version, "open": notices}


def main(directory: Path) -> None:
    lock = tomllib.loads(Path("uv.lock").read_text())
    targets = set()
    for item in lock["package"]:
        if item["source"] == {"editable": "."} and item["name"] == "dataforge-07":
            continue
        if item["source"] != {"registry": "https://pypi.org/simple"}:
            raise ValueError(item["source"])
        targets.add((item["name"], item["version"]))
    if not targets:
        raise ValueError("Empty lock")
    print("LOCKED", len(targets))
    for path in sorted(directory.glob("*.installed.json")):
        installed = json.loads(path.read_text())
        if not installed:
            raise ValueError(path)
        for package in installed:
            name = re.sub("[-_.]+", "-", package["name"]).lower()
            if name in QUARANTINED:
                raise ValueError(f"Training dependency in {path.name}: {name}")
            if name.startswith("dataforge-") and package.get("editable_project_location"):
                continue
            targets.add((name, package["version"]))
        print("INSTALLED", path.name, len(installed))
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        inventory = list(pool.map(metadata, sorted(targets)))
    (directory / "advisories.json").write_text(json.dumps(inventory, sort_keys=True))
    findings = [item for item in inventory if item["open"]]
    print("AUDITED", len(inventory), "ACTIVE", findings)
    if findings:
        raise SystemExit("Unresolved distribution advisories")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
