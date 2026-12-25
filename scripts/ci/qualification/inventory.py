"""Compare installed identities and wheel origins with the operator support index."""

import json
import sys
import tarfile
import zipfile
from configparser import ConfigParser
from email.parser import BytesParser
from pathlib import Path

from dataforge.cli import command_names

matrix = json.loads(Path(sys.argv[1]).read_text())
assert command_names() == {key for row in matrix["effects"] for key in row["commands"]}
home = Path.home()
dist = home / "dist"
sums = {
    line.split()[1]: line.split()[0] for line in (dist / "manifest.sha256").read_text().splitlines()
}
pins = {
    line.split("--hash=sha256:")[1]
    for line in Path(__file__)
    .with_name(f"{sys.version_info.major}.{sys.version_info.minor}.txt")
    .read_text()
    .splitlines()
}
assert {p.name for p in dist.glob("*.whl")} == {name for name in sums if name.endswith(".whl")}
wheels = {}
for file in dist.glob("*.whl"):
    with zipfile.ZipFile(file) as wheel:
        (meta,) = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
        info = BytesParser().parsebytes(wheel.read(meta))
        name = info["Name"].replace("_", "-")
        version, *scripts = matrix["editions"][name]
        assert info["Version"] == version
        assert not any("knowledge base" in p.lower() for p in wheel.namelist())
        parser = ConfigParser()
        if scripts:
            parser.read_string(
                wheel.read(meta.removesuffix("METADATA") + "entry_points.txt").decode()
            )
            assert set(parser["console_scripts"]) == set(scripts)
        wheels[name] = sums[file.name]
core_version = matrix["editions"]["dataforge-07"][0]
stem = f"dataforge_07-{core_version}"
assert {p.name for p in dist.glob("*.tar.gz")} == {f"{stem}.tar.gz"}
with tarfile.open(dist / f"{stem}.tar.gz") as source:
    assert not any("knowledge base" in name.lower() for name in source.getnames())
    metadata = BytesParser().parsebytes(source.extractfile(f"{stem}/PKG-INFO").read())
    assert metadata["Name"].replace("_", "-") == "dataforge-07"
    assert metadata["Version"] == core_version
assert wheels.keys() == matrix["editions"].keys()
editions = {}
notices = json.loads((home / "out/advisories.json").read_text())
metadata_by_wheel = {item["file"]: item for item in notices}
for label in ["host", "worker", *(name for name in wheels if name != "dataforge-reporting-engine")]:
    report = json.loads((home / "out" / f"{label}.json").read_text())
    installed = {}
    for package in report["install"]:
        name = package["metadata"]["name"].lower().replace("_", "-")
        digest = package["download_info"]["archive_info"]["hashes"]["sha256"]
        if name in wheels:
            assert wheels[name] == digest
            installed[name] = digest
        else:
            assert digest in pins
            file = package["download_info"]["url"].split("/")[-1]
            assert not metadata_by_wheel[file]["open"], (label, file, metadata_by_wheel[file])
    expected = {
        "host": {"dataforge-07", "dataforge-reporting-engine"},
        "worker": {"dataforge-reporting-engine"},
    }.get(label, {label})
    if label in ("dataforge-07-dbt", "dataforge-07-mcp"):
        expected.add("dataforge-07")
    assert installed.keys() == expected
    editions[label] = installed
print("INSTALLED", json.dumps(editions, sort_keys=True))
print("ADVISORIES no unresolved PyPI notices in any installed runtime report")
