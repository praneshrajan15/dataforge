"""Check actual repair receipts and physical data under two different authorities."""

import csv
from pathlib import Path

from dataforge.detectors.base import FunctionalDependency, Schema
from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline
from dataforge.transactions.revert import revert_transaction


def write(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows([columns, *rows])
    return path.read_bytes()


def inspect(path, **kwargs):
    return run_repair_pipeline(RepairPipelineRequest(source_path=path, mode="apply", **kwargs))


def sites():
    return [[str(i), f"site{i % 10}", f"zone{i % 10}"] for i in range(500)]


def test_missing_values_are_reviewable_and_never_grant_authority(tmp_path: Path):
    path = tmp_path / "sites.csv"
    rows = sites()
    for row in rows[:10]:
        row[2] = ""
    original = write(path, ["id", "site", "zone"], rows)
    for permissive in (False, True):
        result = inspect(path, allow_unproven_autoapply=permissive)
        assert not result.fixes and not result.receipt.applied
        assert result.receipt.patch_plan_sha256 is None
        assert path.read_bytes() == original
        held = result.receipt.suggested_fixes
        assert sorted((s.row, s.column, s.new_value) for s in held) == [
            (i, "zone", f"zone{i}") for i in range(10)
        ]
        assert all(s.review_reason == "inferred_fd_not_declared" for s in held)
        assert all(s.verification_strength == "plausibility_only" for s in held)
        assert all("49" in s.reason and "site" in s.reason for s in held)
        assert not result.receipt.authoritative_columns


def test_declared_rule_round_trip(tmp_path: Path):
    path = tmp_path / "authorized.csv"
    rows = sites()
    for row in rows[:10]:
        row[2] = ""
    original = write(path, ["id", "site", "zone"], rows)
    schema = Schema(
        columns={"id": "str", "site": "str", "zone": "str"},
        functional_dependencies=(FunctionalDependency(determinant=("site",), dependent="zone"),),
        primary_key_columns=frozenset({"id"}),
    )
    result = inspect(path, schema=schema)
    assert result.receipt.applied and len(result.fixes) == 10, (
        result.failures[:1],
        result.receipt.suggested_fixes[:1],
        result.issues[:1],
    )
    assert result.receipt.independent_verification == "agreed"
    with path.open(newline="", encoding="utf-8") as handle:
        assert list(csv.reader(handle)) == [["id", "site", "zone"], *sites()]
    assert result.receipt.txn_id
    revert_transaction(result.receipt.txn_id, search_root=tmp_path)
    assert path.read_bytes() == original


def test_opposing_keys_and_unobserved_groups_are_explained(tmp_path: Path):
    path = tmp_path / "opposing.csv"
    rows = [[f"r{i}", f"L{i % 3}", f"R{i % 3}", f"fee{i % 3}"] for i in range(30)]
    rows.extend([["r30", "L0", "R1", ""], ["r31", "L1", "R9", ""]])
    original = write(path, ["row", "left", "right", "fee"], rows)
    result = inspect(path)
    assert not result.receipt.suggested_fixes and path.read_bytes() == original
    reasons = {f.row: f.reason for f in result.failures if f.column == "fee"}
    assert "disagree" in reasons[30]
    assert "witness" in reasons[31]


def test_intersection_of_two_keys_beats_both_marginals(tmp_path: Path):
    path = tmp_path / "matrix.csv"
    rows = [[f"r{i}", f"x{i % 3}", f"y{i % 2}", f"p{i % 6}"] for i in range(48)]
    rows[7][-1] = ""
    original = write(path, ["row", "plan", "term", "rate"], rows)
    result = inspect(path)
    proposals = result.receipt.suggested_fixes
    assert [(s.row, s.column, s.new_value) for s in proposals] == [(7, "rate", "p1")]
    assert "plan" in proposals[0].reason and "term" in proposals[0].reason
    assert path.read_bytes() == original


def test_duplicate_copies_and_sentinels_cannot_supply_witnesses(tmp_path: Path):
    path = tmp_path / "copies.csv"
    rows = [["A", "north"]] * 6 + [["B", "south"]] * 6 + [["A", ""], ["B", "NA"]]
    original = write(path, ["route", "area"], rows)
    assert not inspect(path).receipt.suggested_fixes
    assert path.read_bytes() == original


def test_protects_keys_without_disabling_numeric_detection(tmp_path: Path):
    path = tmp_path / "measurement.csv"
    rows = [[str((i * 71) % 500), "1020" if i == 9 else "102"] for i in range(500)]
    original = write(path, ["token", "weight"], rows)
    result = inspect(path)
    found = [(i.column, i.row) for i in result.issues if i.issue_type == "decimal_shift"]
    assert found == [("weight", 9)]
    assert not result.fixes and path.read_bytes() == original
