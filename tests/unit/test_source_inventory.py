"""The lock must take Pillow from a published PyPI release with a live advisory trail."""

import tomllib
from pathlib import Path

import pytest

from scripts.ci import dependency_inventory as inventory

ARCHIVE = (
    "https://github.com/python-pillow/Pillow/archive/"
    "f1d7ae17507a9131ee5f7599dd045a6ef4d40e08.tar.gz"
)


def test_exact_archive_and_install() -> None:
    lock = tomllib.loads(Path("uv.lock").read_text())
    version = inventory.locked_pillow(lock)
    source = next(p for p in lock["package"] if p["name"] == "pillow")
    assert source["source"] == inventory.PYPI
    assert version != "13.0.0"
    assert version != "13.1.0.dev0"
    for change in (
        {"source": {"url": ARCHIVE}},
        {"version": "13.0.0", "source": {"url": ARCHIVE}, "wheels": None},
        {"wheels": []},
        {"wheels": None},
    ):
        with pytest.raises(ValueError):
            inventory.locked_pillow({"package": [source | change]})
    for entries in ([], [source, source]):
        with pytest.raises(ValueError):
            inventory.locked_pillow({"package": entries})


def test_source_findings_are_never_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    notices = [{"id": "GHSA-rr9w-vmjp-9cg9", "withdrawn": None}]

    def registry(url: str) -> dict:
        return {
            "info": {"version": "13.0.0", "yanked": False},
            "urls": ["file"],
            "vulnerabilities": notices,
        }

    monkeypatch.setattr(inventory, "read_json", registry)
    assert inventory.metadata(("pillow", "13.0.0"))["open"] == ["GHSA-rr9w-vmjp-9cg9"]
    notices.append({"id": "NEW", "withdrawn": None})
    assert inventory.metadata(("pillow", "13.0.0"))["open"] == [
        "GHSA-rr9w-vmjp-9cg9",
        "NEW",
    ]
    notices[0]["withdrawn"] = "2027-01-02"
    assert inventory.metadata(("pillow", "13.0.0"))["open"] == ["NEW"]
