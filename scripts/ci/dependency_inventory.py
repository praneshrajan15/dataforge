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
PYPI = {"registry": "https://pypi.org/simple"}
PILLOW_PROFILES = {"all.installed.json", "dev.installed.json"}


def locked_pillow(lock: dict) -> str:
    entries = [item for item in lock["package"] if item["name"] == "pillow"]
    if len(entries) != 1:
        raise ValueError("Expected a single locked Pillow release")
    item = entries[0]
    if item["source"] != PYPI or not item.get("version") or not item.get("wheels"):
        raise ValueError("Unexpected Pillow source or missing wheels")
    return item["version"]


def read_json(request: str | urllib.request.Request) -> dict:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    raise RuntimeError("Unreachable")


def metadata(pair: tuple[str, str]) -> dict[str, object]:
    name, version = pair
    if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(r"[\w.+!-]+", version):
        raise ValueError(pair)
    data = read_json(f"https://pypi.org/pypi/{name}/{version}/json")
    if data["info"]["yanked"] or not data["urls"]:
        raise ValueError(f"Unavailable release {pair}")
    notices = [v["id"] for v in data["vulnerabilities"] if not v.get("withdrawn")]
    return {"package": name, "version": version, "open": notices}


def main(directory: Path) -> None:
    lock = tomllib.loads(Path("uv.lock").read_text())
    pillow_version = locked_pillow(lock)
    targets = set()
    for item in lock["package"]:
        if item["source"] == {"editable": "."} and item["name"] == "dataforge-07":
            continue
        if item["source"] != PYPI:
            raise ValueError(item["source"])
        targets.add((item["name"], item["version"]))
    if not targets:
        raise ValueError("Empty lock")
    print("LOCKED", len(targets))
    paths = sorted(directory.glob("*.installed.json"))
    expected = {f"{name}.installed.json" for name in ("all", "dev", "play")}
    if not expected <= {path.name for path in paths}:
        raise ValueError("Missing environment inventory")
    for path in paths:
        installed = json.loads(path.read_text())
        if not installed:
            raise ValueError(path)
        has_pillow = False
        for package in installed:
            name = re.sub("[-_.]+", "-", package["name"]).lower()
            if name in QUARANTINED:
                raise ValueError(f"Training dependency in {path.name}: {name}")
            if name.startswith("dataforge-") and package.get("editable_project_location"):
                continue
            if name == "pillow":
                if package["version"] != pillow_version or has_pillow:
                    raise ValueError(f"Unexpected Pillow installation in {path.name}")
                has_pillow = True
            targets.add((name, package["version"]))
        if has_pillow != (path.name in PILLOW_PROFILES):
            raise ValueError(f"Unexpected Pillow scope in {path.name}")
        print("INSTALLED", path.name, len(installed))
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        inventory = list(pool.map(metadata, sorted(targets)))
    (directory / "advisories.json").write_text(json.dumps(inventory, sort_keys=True))
    findings = [item for item in inventory if item["open"]]
    print("AUDITED", len(inventory), "ACTIVE", findings)
    if findings:
        raise SystemExit("Unresolved distribution advisories")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: dependency_inventory.py DIRECTORY|--audit-source")
    if sys.argv[1] == "--audit-source":
        version = locked_pillow(tomllib.loads(Path("uv.lock").read_text()))
        audit = metadata(("pillow", version))
        print(json.dumps(audit, sort_keys=True))
        if audit["open"]:
            raise SystemExit("Unresolved distribution advisories")
    elif sys.argv[1].startswith("-"):
        raise SystemExit("usage: dependency_inventory.py DIRECTORY|--audit-source")
    else:
        main(Path(sys.argv[1]))
