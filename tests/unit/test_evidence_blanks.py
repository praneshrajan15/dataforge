"""Check actual repair receipts and physical data under two different authorities."""

import csv
import hashlib
import json
from pathlib import Path

from typer.testing import CliRunner

from dataforge.cli import app
from dataforge.detectors.base import FunctionalDependency, Schema
from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline
from dataforge.schema_inference import (
    ConstraintCandidate,
    ConstraintReviewArtifact,
    ReviewedConstraintCandidate,
)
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


def test_declared_peer_blanks_need_joint_proof_and_an_unchanged_donor(tmp_path: Path):
    path = tmp_path / "joint.csv"
    rows = [[f"i{i}", f"A{i % 3}", f"v{i % 3}"] for i in range(30)]
    expected = [r.copy() for r in rows]
    for i in (0, 3, 6, 1, *range(2, 30, 3)):
        rows[i][2] = ""
        if i % 3 == 2:
            expected[i][2] = ""
    columns = ["id", "team", "tier"]
    original = write(path, columns, rows)
    fd = FunctionalDependency(determinant=("team",), dependent="tier")
    for protected in (True, False):
        schema = Schema(
            columns=dict.fromkeys(columns, "str"),
            functional_dependencies=(fd,),
            pii_columns=frozenset({"tier"} if protected else ()),
        )
        result = inspect(path, schema=schema)
        if protected:
            assert not result.fixes and path.read_bytes() == original
            continue
        assert sorted(f.row for f in result.fixes) == [0, 1, 3, 6]
        with path.open(newline="", encoding="utf-8") as handle:
            assert list(csv.reader(handle)) == [columns, *expected]
        assert result.receipt.independent_verification == "agreed"
        revert_transaction(result.receipt.txn_id, search_root=tmp_path)
        assert path.read_bytes() == original


def test_reviewed_dependency_cannot_borrow_a_different_declaration(tmp_path: Path):
    path = tmp_path / "review.csv"
    rows = [[f"r{i}", f"C{i % 3}", f"city{i % 3}"] for i in range(30)]
    rows[0][2] = ""
    original = write(path, ["record", "code", "city"], rows)
    artifact = ConstraintReviewArtifact(
        source_path=str(path),
        source_sha256=hashlib.sha256(original).hexdigest(),
        row_count=len(rows),
        candidates=[
            ReviewedConstraintCandidate(
                candidate_id="cnd-0123456789abcdef",
                decision="accepted",
                candidate=ConstraintCandidate(
                    kind="functional_dependency",
                    columns=("code",),
                    dependent="city",
                    evidence="A reviewer accepted the observed pairs.",
                    confidence=1.0,
                ),
            )
        ],
    )
    schema = Schema(
        columns={"record": "str", "code": "str", "city": "str"},
        functional_dependencies=(FunctionalDependency(determinant=("record",), dependent="city"),),
    )
    for declaration in (None, schema):
        result = inspect(path, schema=declaration, constraints=artifact)
        assert result.receipt.accepted_constraint_ids
        assert not result.fixes and path.read_bytes() == original


def test_missing_code_is_protected_in_a_disputed_group(tmp_path: Path):
    path = tmp_path / "ambiguous.csv"
    rows = [[f"r{i}", "pool", "north"] for i in range(20)]
    rows[0][2] = ""
    rows[1][2] = "NA"
    original = write(path, ["record", "group", "region"], rows)
    result = inspect(
        path,
        schema=Schema(
            columns={"record": "str", "group": "str", "region": "str"},
            functional_dependencies=(
                FunctionalDependency(determinant=("group",), dependent="region"),
            ),
        ),
    )
    assert not result.fixes and path.read_bytes() == original


def test_no_partial_answer_when_the_explanation_search_is_limited(tmp_path: Path, monkeypatch):
    path = tmp_path / "limited.csv"
    rows = sites()
    rows[0][2] = ""
    original = write(path, ["id", "site", "zone"], rows)
    monkeypatch.setattr("dataforge.repairers.blank_evidence._MAX_VISITS", 10)
    result = inspect(path)
    assert not result.receipt.suggested_fixes and path.read_bytes() == original
    assert any("work limit" in f.reason for f in result.failures)


def test_scope_exceptions_and_exact_lost_decimal_evidence(tmp_path: Path):
    path = tmp_path / "scoped.csv"
    rows = []
    for period in ("spring", "fall"):
        for step in range(6):
            for copy in range(9):
                unit = f"u{step}"
                if period == "spring" and copy == 0:
                    unit = "exception"
                rows.append([f"r{len(rows)}", period, f"g{step}", unit, f"{11 * (step + 1)}.25"])
    rows[1][3] = ""
    rows[55][3] = ""
    rows[3][4] = "1125"
    original = write(path, ["ref", "period", "grade", "unit", "value"], rows)
    result = inspect(path)
    held = {(s.row, s.column): s for s in result.receipt.suggested_fixes}
    assert (1, "unit") not in held
    assert held[55, "unit"].new_value == "u0"
    assert held[3, "value"].old_value == "1125"
    assert held[3, "value"].new_value == "11.25"
    assert not result.fixes and path.read_bytes() == original


def test_held_intermediate_edit_cannot_prove_a_final_patch(tmp_path: Path):
    path = tmp_path / "linked.csv"
    rows = [[f"r{i}", f"s{i % 10}", f"z{i % 10}", "102"] for i in range(500)]
    rows[0][2:] = ["", "1020"]
    # A second missing zone has no dependency on the held decimal shift.
    rows[1][2] = ""
    columns = ["record", "site", "zone", "weight"]
    original = write(path, columns, rows)
    result = inspect(
        path,
        schema=Schema(
            columns=dict.fromkeys(columns, "str"),
            functional_dependencies=(
                FunctionalDependency(determinant=("site",), dependent="zone"),
                FunctionalDependency(determinant=("zone",), dependent="weight"),
            ),
        ),
    )
    assert [(f.row, f.column, f.new_value) for f in result.fixes] == [(1, "zone", "z1")]
    assert any(s.column == "weight" for s in result.receipt.suggested_fixes)
    assert any(f.row == 0 and f.column == "zone" for f in result.failures)
    rows[1][2] = "z1"
    with path.open(newline="", encoding="utf-8") as handle:
        assert list(csv.reader(handle)) == [columns, *rows]
    revert_transaction(result.receipt.txn_id, search_root=tmp_path)
    assert path.read_bytes() == original


def test_a_sentinel_majority_cannot_replace_the_only_known_value(tmp_path: Path):
    path = tmp_path / "region.csv"
    rows = [[f"r{i}", "one", "NA" if i else "East"] for i in range(10)]
    original = write(path, ["record", "site", "region"], rows)
    schema = Schema(
        columns={"record": "str", "site": "str", "region": "str"},
        functional_dependencies=(FunctionalDependency(determinant=("site",), dependent="region"),),
    )
    result = inspect(path, schema=schema)
    assert not result.fixes and path.read_bytes() == original


def test_cli_separates_held_values_from_writes_and_preserves_gapped_codes(tmp_path: Path):
    path = tmp_path / "gaps.csv"
    rows = [[str(i), f"{i}.0", f"s{i % 5}", f"z{i % 5}"] for i in range(500) if i % 7]
    rows[0][3] = ""
    original = write(path, ["token", "member_id", "site", "zone"], rows)
    result = CliRunner().invoke(app, ["repair", str(path), "--apply", "--json"])
    assert result.exit_code == 1
    receipt = json.loads(result.output)["receipt"]
    assert not receipt["applied"] and not receipt["applied_fixes"]
    assert [(s["column"], s["new_value"]) for s in receipt["suggested_fixes"]] == [("zone", "z1")]
    assert path.read_bytes() == original


def moving_site():
    columns = ["task", "team", "site", "zone"]
    rows = [
        ["a", "dispatch", "old", "north"],
        ["b", "dispatch", "new", "north"],
        ["c", "dispatch", "new", "north"],
        ["d", "dispatch", "new", "north"],
        ["e", "staff", "old", ""],
        ["f", "sales", "other", "east"],
        ["g", "sales", "other", "east"],
        ["h", "sales", "other", ""],
    ]
    schema = Schema(
        columns=dict.fromkeys(columns, "str"),
        primary_key_columns=frozenset({"task"}),
        functional_dependencies=(
            FunctionalDependency(determinant=("team",), dependent="site"),
            FunctionalDependency(determinant=("site",), dependent="zone"),
        ),
    )
    return columns, rows, schema


def test_moved_donor_cannot_justify_an_orphaned_blank(tmp_path: Path):
    path = tmp_path / "moved.csv"
    columns, rows, schema = moving_site()
    original = write(path, columns, rows)
    result = inspect(path, schema=schema)
    with path.open(newline="", encoding="utf-8") as handle:
        observed = list(csv.reader(handle))
    rows[0][2] = "new"
    rows[7][3] = "east"
    assert observed == [columns, *rows]
    assert sorted((f.row, f.column) for f in result.fixes) == [(0, "site"), (7, "zone")]
    assert any(f.row == 4 and "witness" in f.reason for f in result.failures)
    revert_transaction(result.receipt.txn_id, search_root=tmp_path)
    assert path.read_bytes() == original


def test_last_witness_on_agent_and_duckdb_paths(tmp_path: Path):
    import duckdb

    from dataforge.agent import AgentRepairRequest, run_agent_repair
    from dataforge.stores.duckdb import DuckDBStore
    from dataforge.stores.repair import run_table_store_repair
    from dataforge.transactions.log import find_transaction_log, load_transaction

    columns, rows, schema = moving_site()
    expected = [row.copy() for row in rows]
    expected[0][2] = "new"
    expected[7][3] = "east"
    path = tmp_path / "agent.csv"
    original = write(path, columns, rows)
    agent = run_agent_repair(
        AgentRepairRequest(source_path=path, mode="apply", policy="deterministic", schema=schema)
    )
    with path.open(newline="", encoding="utf-8") as handle:
        assert list(csv.reader(handle)) == [columns, *expected]
    assert any("witness" in fix.verifier_reason for fix in agent.held_fixes)
    revert_transaction(agent.txn_id, search_root=tmp_path)
    assert path.read_bytes() == original

    database = tmp_path / "moves.duckdb"
    with duckdb.connect(str(database)) as db:
        db.execute("CREATE TABLE moves(task VARCHAR, team VARCHAR, site VARCHAR, zone VARCHAR)")
        db.executemany("INSERT INTO moves VALUES (?, ?, ?, ?)", rows)
    store = DuckDBStore(database_path=database, relation="moves", row_identity_columns=("task",))
    run = run_table_store_repair(store, mode="apply", schema=schema, state_root=tmp_path)
    with duckdb.connect(str(database), read_only=True) as db:
        observed = db.execute("SELECT * FROM moves ORDER BY task").fetchall()
        assert observed == list(map(tuple, expected))
    assert any("witness" in fix["reason"] for fix in run.held_fixes)
    log = find_transaction_log(run.apply_receipt.txn_id, search_root=tmp_path)
    store.revert_transaction(load_transaction(log), log_path=log)
    with duckdb.connect(str(database), read_only=True) as db:
        assert db.execute("SELECT * FROM moves ORDER BY task").fetchall() == list(map(tuple, rows))


def test_second_unchanged_witness_keeps_the_fill_available(tmp_path: Path):
    path = tmp_path / "independent.csv"
    columns, rows, schema = moving_site()
    rows.append(["i", "staff", "old", "north"])
    original = write(path, columns, rows)
    result = inspect(path, schema=schema)
    cells = sorted((f.row, f.column) for f in result.fixes)
    assert cells == [(0, "site"), (4, "zone"), (7, "zone")]
    rows[0][2] = "new"
    rows[4][3] = "north"
    rows[7][3] = "east"
    with path.open(newline="", encoding="utf-8") as handle:
        assert list(csv.reader(handle)) == [columns, *rows]
    revert_transaction(result.receipt.txn_id, search_root=tmp_path)
    assert path.read_bytes() == original
