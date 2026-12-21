"""Calibration CLI storage and resume regressions."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from dataforge.calibration_session import load_calibration_session
from dataforge.cli import app

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux session storage")
runner = CliRunner()


@pytest.fixture
def source(tmp_path: Path) -> Path:
    source = tmp_path / "hospital.csv"
    fixture = Path(__file__).resolve().parents[2] / "fixtures" / "hospital_10rows.csv"
    source.write_bytes(fixture.read_bytes())
    return source


def test_calibration_session_resume_and_reset(source: Path) -> None:
    args = ["calibrate", str(source), "--json"]
    first = runner.invoke(app, args)
    assert first.exit_code == 0, (first.output, first.exception)
    path = Path(json.loads(first.stdout)["session_path"])
    assert path == source.parent / ".dataforge" / "calibration" / "session.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    session = load_calibration_session(path)

    sample = session.samples[0]
    resumed = runner.invoke(app, [*args, "--label", f"{sample.row}:{sample.column}=error"])
    assert resumed.exit_code == 0, (resumed.output, resumed.exception)
    updated = load_calibration_session(path)
    assert updated.session_id == session.session_id
    assert updated.samples[0].decision == "error"

    with source.open("ab") as handle:
        handle.write(b"\n")
    stale = runner.invoke(app, args)
    assert stale.exit_code == 2
    assert "different bytes" in " ".join(stale.stderr.split())
    assert load_calibration_session(path) == updated

    reset = runner.invoke(app, [*args, "--reset"])
    assert reset.exit_code == 0, (reset.output, reset.exception)
    assert load_calibration_session(path).session_id != session.session_id


def test_calibration_requires_a_protected_source_directory(source: Path) -> None:
    source.parent.chmod(0o770)
    result = runner.invoke(app, ["calibrate", str(source), "--reset"])
    assert result.exit_code == 2
    assert "Untrusted calibration session directory" in result.stderr
    assert not (source.parent / ".dataforge").exists()


def test_calibration_refuses_a_linked_state_directory(source: Path) -> None:
    state = source.parent / ".dataforge"
    state.symlink_to(source.parent / "missing-state", target_is_directory=True)
    result = runner.invoke(app, ["calibrate", str(source), "--reset"])
    assert result.exit_code == 2
    assert "Could not open calibration session" in result.stderr
    assert state.is_symlink()
    assert not (source.parent / "missing-state").exists()


def test_reset_replaces_only_the_session_entry(source: Path) -> None:
    path = source.parent / ".dataforge" / "calibration" / "session.json"
    path.parent.mkdir(parents=True)
    target = source.parent / "missing-session"
    path.symlink_to(target)

    resume = runner.invoke(app, ["calibrate", str(source)])
    assert resume.exit_code == 2
    assert path.is_symlink()

    reset = runner.invoke(app, ["calibrate", str(source), "--reset"])
    assert reset.exit_code == 0, (reset.output, reset.exception)
    assert not path.is_symlink()
    assert not target.exists()
    assert load_calibration_session(path).samples


def test_proposal_checkpoint_survives_interruption(
    source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataforge import spend
    from dataforge.agent import providers
    from dataforge.bench import runner as bench_runner
    from dataforge.cli import calibrate
    from dataforge.cli.common import read_csv
    from dataforge.repairers import contract, llm_corrector

    first = runner.invoke(app, ["calibrate", str(source), "--json"])
    assert first.exit_code == 0, (first.output, first.exception)
    path = Path(json.loads(first.stdout)["session_path"])
    artifact = load_calibration_session(path)

    monkeypatch.setattr(providers, "get_provider_name", lambda: "azure")
    monkeypatch.setattr(providers, "resolve_model", lambda provider: "local-test")
    monkeypatch.setattr(spend, "require_price_for", lambda provider, model: None)
    monkeypatch.setattr(
        bench_runner, "_build_azure_client", lambda: SimpleNamespace(model="test", cumulative_usd=0)
    )
    fix = SimpleNamespace(fix=SimpleNamespace(new_value="test repair"), confidence=0.75)
    monkeypatch.setattr(
        llm_corrector,
        "LLMCorrectorRepairer",
        lambda **kwargs: SimpleNamespace(
            _constraints_for=lambda *args: None, propose=lambda *args: fix
        ),
    )
    monkeypatch.setattr(
        contract,
        "build_correction_contract",
        lambda *args: SimpleNamespace(is_cell_correction=True),
    )

    def interrupt(*args: object) -> None:
        raise InterruptedError("offline test interruption")

    monkeypatch.setattr(calibrate, "_write_propose_receipt", interrupt)
    with pytest.raises(InterruptedError, match="offline test interruption"):
        calibrate._propose_repairs(
            artifact, read_csv(source), max_usd=1, session_path=path, checkpoint_every=1
        )

    checkpoint = load_calibration_session(path)
    assert checkpoint.session_id == artifact.session_id
    assert sum(sample.proposed_repair == "test repair" for sample in checkpoint.samples) == 1
