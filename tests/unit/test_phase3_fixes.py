"""Regression tests for Phase 3 truthfulness and core logic bug fixes."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from dataforge.causal.pc import _mutual_information_p_value
from dataforge.detectors.base import Issue
from dataforge.engine.repair import (
    ExternalFix,
    RepairAttempt,
    VerifyAndApplyRequest,
    _receipt_verifier_verdict,
    _verifier_kind_for_result,
    verify_and_apply,
)
from dataforge.metrics.trust_ledger import clopper_pearson_upper
from dataforge.verifier.schema import Schema


def test_clopper_pearson_upper_does_not_overflow_above_1029() -> None:
    bound_1030 = clopper_pearson_upper(515, 1030, confidence=0.95)
    assert 0.5 < bound_1030 < 0.55
    bound_5000 = clopper_pearson_upper(250, 5000, confidence=0.95)
    assert 0.05 < bound_5000 < 0.06


def test_causal_mixed_type_independence_reaches_alpha_005() -> None:
    cats = pd.Series(["a"] * 40 + ["b"] * 40)
    nums = pd.Series([str(float(i)) for i in range(40)] + [str(float(100 + i)) for i in range(40)])
    p_value = _mutual_information_p_value(cats, nums)
    assert p_value < 0.05


def test_verifier_kind_and_receipt_verdict_truthfulness() -> None:
    assert (
        _verifier_kind_for_result("DirectVerifier rejected value", used_differential=False)
        == "direct"
    )
    assert (
        _verifier_kind_for_result("verifiers disagreed", used_differential=True) == "differential"
    )
    assert _verifier_kind_for_result("unsat core", used_differential=False) == "smt"

    issue = Issue(
        row=0,
        column="city",
        issue_type="type_mismatch",
        severity="review",
        confidence=0.9,
        actual="Chicgo",
        expected="Chicago",
        reason="typo",
        detector_id="typo",
    )
    attempts = [
        [
            RepairAttempt(
                attempt_number=1,
                issue=issue,
                status="rejected",
                reason="unsat",
            ),
            RepairAttempt(
                attempt_number=2,
                issue=issue,
                status="attempted_not_fixed",
                reason="exhausted",
            ),
        ]
    ]
    assert _receipt_verifier_verdict([], [], attempts) == "reject"


def test_verify_and_apply_reports_reject_not_not_run(tmp_path: Path) -> None:
    from dataforge.verifier.schema import FunctionalDependency

    csv_path = tmp_path / "data.csv"
    csv_path.write_text("zip,city\n60601,Chicago\n60601,Chicago\n", encoding="utf-8")
    schema = Schema(
        columns={"zip": "str", "city": "str"},
        functional_dependencies=[FunctionalDependency(determinant=("zip",), dependent="city")],
    )
    result = verify_and_apply(
        VerifyAndApplyRequest(
            source_path=csv_path,
            fixes=[ExternalFix(row=0, column="city", new_value="Nowhere")],
            mode="dry_run",
            schema=schema,
            confirm_escalations=True,
        )
    )
    assert result.receipt.verifier_verdict in {"reject", "unknown"}
    assert result.receipt.independent_verification != "agreed"


def test_dbt_config_uses_profile_mode_and_guards_null_target(tmp_path: Path) -> None:
    from dataforge_dbt.config import load_config

    profiles = tmp_path / "profiles.yml"
    profiles.write_text(
        "demo:\n"
        "  dataforge:\n"
        "    mode: refuse\n"
        "    target_path: null\n"
        "  outputs:\n"
        "    dev:\n"
        "      type: duckdb\n"
        "      path: dev.duckdb\n",
        encoding="utf-8",
    )
    cfg = load_config(
        mode=None,  # type: ignore[arg-type]
        target_path=tmp_path / "default_target",
        profiles_path=profiles,
        profile_name="demo",
    )
    assert cfg.mode == "refuse"
    assert cfg.target_path == tmp_path / "default_target"


def test_playground_model_health_reports_quarantined() -> None:
    import ast

    source = (Path(__file__).resolve().parents[2] / "playground-model" / "app.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    health_fn = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "health"
    )
    ns: dict[str, object] = {
        "json": json,
        "MODEL_ID": "test",
        "MAX_NEW_TOKENS_CAP": 64,
        "MAX_MESSAGES": 4,
    }
    exec(compile(ast.Module(body=[health_fn], type_ignores=[]), "app.py", "exec"), ns)
    payload = json.loads(ns["health"]())  # type: ignore[operator]
    assert payload["status"] == "quarantined"
    assert payload["model_loaded"] is False


def test_env_server_remember_env_preserves_existing_default() -> None:
    from dataforge.env import server as env_server

    env_server._sessions.clear()
    env_server._default_env = None
    first = SimpleNamespace(close=lambda: None)
    second = SimpleNamespace(close=lambda: None)
    env_server._remember_env(first, "ep-1")  # type: ignore[arg-type]
    env_server._remember_env(second, "ep-2")  # type: ignore[arg-type]
    assert env_server._default_env is first
    env_server._sessions.clear()
    env_server._default_env = None
