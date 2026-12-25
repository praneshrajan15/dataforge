"""OpenEnv-core adapter smoke tests."""

from __future__ import annotations

import pytest


@pytest.mark.integration
def test_openenv_core_adapter_reset_step_close() -> None:
    """Verify DataForge implements OpenEnv core Environment semantics."""
    openenv_core = pytest.importorskip("openenv.core.env_server")
    del openenv_core

    from dataforge.env.openenv_core import DataForgeOpenEnv, DataForgeOpenEnvAction

    env = DataForgeOpenEnv()
    observation = env.reset(seed=42)
    assert observation.done is False
    assert observation.step_budget_remaining > 0

    stepped = env.step(
        DataForgeOpenEnvAction(action_type="INSPECT_ROWS", row_indices=[0], metadata={})
    )
    assert stepped.latest_result is not None
    assert stepped.latest_result["success"] is True

    # A tiny caller budget must stop even a valid pattern and leave the episode usable.
    pattern = DataForgeOpenEnvAction(
        action_type="PATTERN_MATCH", column="zip_code", regex=r"^\d{5}$"
    )
    timed_out = env.step(pattern, timeout_s=1e-9)
    assert timed_out.latest_result is not None
    assert timed_out.latest_result["success"] is False
    assert timed_out.latest_result["error"]["reason"] == "Regex evaluation timed out"
    recovered = env.step(pattern)
    assert recovered.latest_result is not None
    assert recovered.latest_result["success"] is True

    env.close()
