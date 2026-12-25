"""The only source build in the lock must retain its audit trail."""

import tomllib
from pathlib import Path

import pytest

from scripts.ci import dependency_inventory as inventory


def test_exact_archive_and_install() -> None:
    lock = tomllib.loads(Path("uv.lock").read_text())
    inventory.check_source(lock)
    source = next(p for p in lock["package"] if p["name"] == "pillow")
    for change in (
        {"source": {"url": inventory.ARCHIVE + ".other"}},
        {"sdist": {"hash": "sha256:" + "0" * 64}},
        {"version": "13.0.0"},
        {"wheels": [{"url": "unexpected"}]},
    ):
        with pytest.raises(ValueError):
            inventory.check_source({"package": [source | change]})
    for entries in ([], [source, source]):
        with pytest.raises(ValueError):
            inventory.check_source({"package": entries})

    origin = {"url": inventory.ARCHIVE, "archive_info": {}}
    version = inventory.PIN[1]
    inventory.check_install(version, origin, locked=True)
    with pytest.raises(ValueError):
        inventory.check_install(version, origin, locked=False)
    origin["archive_info"] = {"hashes": {"sha256": inventory.DIGEST}}
    inventory.check_install(version, origin, locked=False)
    for locked in (True, False):
        with pytest.raises(ValueError):
            inventory.check_install("13.0.0", origin, locked=locked)
        with pytest.raises(ValueError):
            inventory.check_install(version, origin | {"url": "unexpected"}, locked=locked)
        tampered = origin | {"archive_info": {"hashes": {"sha256": "0" * 64}}}
        with pytest.raises(ValueError):
            inventory.check_install(version, tampered, locked=locked)


def test_source_findings_are_never_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = [inventory.ADVISORY]
    notices = {"commit": [], "version": []}

    def query(data):
        if data.get("version") == inventory.BASE[1]:
            return baseline
        return notices["commit" if "commit" in data else "version"]

    def registry(url):
        return {
            "info": {"version": inventory.BASE[1], "yanked": False},
            "urls": ["file"],
            "vulnerabilities": [{"id": inventory.ADVISORY}],
        }

    monkeypatch.setattr(inventory, "osv", query)
    monkeypatch.setattr(inventory, "read_json", registry)
    assert inventory.metadata(inventory.PIN)["open"] == []
    notices["commit"].append(inventory.ADVISORY)
    assert inventory.metadata(inventory.PIN)["open"] == [inventory.ADVISORY]
    notices["version"].append("NEW")
    assert inventory.metadata(inventory.PIN)["open"] == [inventory.ADVISORY, "NEW"]
    baseline.clear()
    with pytest.raises(ValueError, match="baseline"):
        inventory.metadata(inventory.PIN)
