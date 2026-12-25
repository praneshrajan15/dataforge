"""Inspect all locked distributions plus explicitly acquired environment inventories."""

import concurrent.futures
import importlib.metadata
import json
import re
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

QUARANTINED = {"transformers", "accelerate", "peft", "trl", "bitsandbytes"}


# Temporary upstream fix for GHSA-rr9w-vmjp-9cg9. This exact source is used only
# for tooling. Remove the source pin and checks together on a fixed PyPI release.
FIX = "f1d7ae17507a9131ee5f7599dd045a6ef4d40e08"
ARCHIVE = f"https://github.com/python-pillow/Pillow/archive/{FIX}.tar.gz"
DIGEST = "df52016021bf423b62e56a09d5feb303d3ff429c320df4b2dbe7dff6bff25e05"
PIN = ("pillow", "13.1.0.dev0")
BASE = ("pillow", "13.0.0")
ADVISORY = "GHSA-rr9w-vmjp-9cg9"


def check_source(lock: dict) -> None:
    entries = [item for item in lock["package"] if item["name"] == PIN[0]]
    if len(entries) != 1:
        raise ValueError("Expected a single locked Pillow source")
    item = entries[0]
    if (
        item["version"] != PIN[1]
        or item["source"] != {"url": ARCHIVE}
        or item.get("sdist") != {"hash": f"sha256:{DIGEST}"}
        or item.get("wheels")
    ):
        raise ValueError("Unexpected Pillow release, archive or digest")


def check_install(version: str, origin: dict, *, locked: bool) -> None:
    # uv verifies the hash from uv.lock but may leave archive_info empty.
    # pip receives a URL with #sha256 and records that digest in direct_url.json.
    info = origin["archive_info"]
    if (
        version != PIN[1]
        or origin["url"] != ARCHIVE
        or set(origin) != {"url", "archive_info"}
        or not isinstance(info, dict)
        or (not locked and info.get("hashes", {}).get("sha256") != DIGEST)
        or info.get("hashes", {}).get("sha256", DIGEST) != DIGEST
        or info.get("hash", f"sha256={DIGEST}") != f"sha256={DIGEST}"
    ):
        raise ValueError("Unexpected installed Pillow origin")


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


def osv(query: dict) -> list[str]:
    request = urllib.request.Request(
        "https://api.osv.dev/v1/query",
        data=json.dumps(query).encode(),
        headers={"Content-Type": "application/json"},
    )
    result = read_json(request)
    if not isinstance(result, dict) or set(result) - {"vulns"}:
        raise ValueError("Incomplete OSV response")
    return [v["id"] for v in result.get("vulns", []) if not v.get("withdrawn")]


def source_audit() -> dict:
    # A development archive has no release page. Require a positive control,
    # both independent OSV lookups and a review on any new baseline finding.
    baseline = metadata(BASE)
    package = {"ecosystem": "PyPI", "name": PIN[0]}
    control = osv({"package": package, "version": BASE[1]})
    if baseline["open"] != [ADVISORY] or control != [ADVISORY]:
        raise ValueError(f"Review changed Pillow baseline: {baseline} {control}")
    if read_json("https://pypi.org/pypi/pillow/json")["info"]["version"] != BASE[1]:
        raise ValueError("Review newer Pillow release and retire the temporary source pin")
    by_commit = osv({"commit": FIX})
    by_version = osv({"package": package, "version": PIN[1]})
    return {
        "package": PIN[0],
        "version": PIN[1],
        "source": ARCHIVE,
        "sha256": DIGEST,
        "baseline": baseline,
        "osv_control": control,
        "commit_findings": by_commit,
        "version_findings": by_version,
        "open": sorted(set(by_commit + by_version)),
    }


def metadata(pair: tuple[str, str]) -> dict[str, object]:
    name, version = pair
    if not re.fullmatch(r"[a-z0-9-]+", name) or not re.fullmatch(r"[\w.+!-]+", version):
        raise ValueError(pair)
    if pair == PIN:
        return source_audit()
    data = read_json(f"https://pypi.org/pypi/{name}/{version}/json")
    if data["info"]["yanked"] or not data["urls"]:
        raise ValueError(f"Unavailable release {pair}")
    notices = [v["id"] for v in data["vulnerabilities"] if not v.get("withdrawn")]
    return {"package": name, "version": version, "open": notices}


def main(directory: Path) -> None:
    lock = tomllib.loads(Path("uv.lock").read_text())
    check_source(lock)
    targets = set()
    for item in lock["package"]:
        if item["source"] == {"editable": "."} and item["name"] == "dataforge-07":
            continue
        if (item["name"], item["version"]) == PIN:
            targets.add(PIN)
            continue
        if item["source"] != {"registry": "https://pypi.org/simple"}:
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
        has_pin = False
        for package in installed:
            name = re.sub("[-_.]+", "-", package["name"]).lower()
            if name in QUARANTINED:
                raise ValueError(f"Training dependency in {path.name}: {name}")
            if name.startswith("dataforge-") and package.get("editable_project_location"):
                continue
            if name == PIN[0]:
                if (name, package["version"]) != PIN or has_pin:
                    raise ValueError(f"Unexpected Pillow installation in {path.name}")
                has_pin = True
            targets.add((name, package["version"]))
        if has_pin != (path.name in {"all.installed.json", "dev.installed.json"}):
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
    mode = sys.argv[1]
    if mode.startswith("--"):
        check_source(tomllib.loads(Path("uv.lock").read_text()))
    if mode == "--requirement":
        print(f"pillow @ {ARCHIVE}#sha256={DIGEST}")
    elif mode in {"--check-installed", "--check-locked"}:
        dist = importlib.metadata.distribution(PIN[0])
        origin = json.loads(dist.read_text("direct_url.json") or "{}")
        check_install(dist.version, origin, locked=mode == "--check-locked")
        print("Verified installed Pillow", dist.version, ARCHIVE)
    elif mode == "--audit-source":
        audit = source_audit()
        print(json.dumps(audit, sort_keys=True))
        if audit["open"]:
            raise SystemExit("Unresolved source advisories")
    else:
        main(Path(mode))
