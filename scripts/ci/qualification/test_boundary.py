"""Failure probes for the installed package. Use only disposable synthetic files."""

import os
from pathlib import Path

import pytest
from typer import BadParameter

from dataforge.cli.verify_apply import _load_fixes
from dataforge.detectors.base import Schema
from dataforge.engine.repair import ExternalFix, VerifyAndApplyRequest, verify_and_apply
from dataforge.transactions.log import snapshot_path_for
from dataforge.transactions.revert import TransactionRevertError, revert_transaction

SOURCE = b"id,score\n01,10\n02,20\n03,30\n"


def change(path, score="15"):
    return verify_and_apply(
        VerifyAndApplyRequest(
            source_path=path,
            mode="apply",
            confirm_escalations=True,
            schema=Schema(columns={"id": "str", "score": "float"}),
            fixes=[ExternalFix(row=0, column="score", new_value=score)],
        )
    ).receipt


@pytest.mark.parametrize(
    "raw",
    [
        SOURCE + b"04,40,protected\n",
        SOURCE + b"04\n",
        SOURCE + b'0"4,40\n',
        SOURCE + b'"04,40\n',
        SOURCE + b"0\x004,40\n",
        b"id,score,id\nold,10,01\nother,20,02\nlast,30,03\n",
    ],
)
def test_invalid_shape(tmp_path, raw):
    path = tmp_path / "data.csv"
    path.write_bytes(raw)
    try:
        result = change(path)
    except (ValueError, RuntimeError):
        pass
    else:
        assert not result.applied
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    "field",
    [
        '"row":true',
        '"row":1.9',
        '"row":0,"row":1',
        '"row":0,"expected_old_valu":"wrong"',
    ],
)
def test_invalid_instruction(tmp_path, field):
    f = tmp_path / "fixes.json"
    f.write_text("[{" + field + ',"column":"score","new_value":"25"}]')
    with pytest.raises(BadParameter):
        _load_fixes(str(f))
    with pytest.raises(ValueError):
        ExternalFix.model_validate_json(f.read_text()[1:-1])


def test_hidden_duplicate_selector():
    with pytest.raises(ValueError, match="Duplicate"):
        VerifyAndApplyRequest.model_validate_json(
            '{"source_path":"a.csv","fixes":[{"where":{"id":"1","id":"2"},'
            '"column":"score","new_value":"15"}]}'
        )


def test_corrupt_snapshot_never_visible(tmp_path, monkeypatch):
    path = tmp_path / "data.csv"
    path.write_bytes(SOURCE)
    receipt = change(path)
    assert receipt.applied
    snapshot_path_for(path, receipt.txn_id).write_bytes(b"corrupt")
    observed = []
    rename = os.replace

    def observe(src, dst):
        rename(src, dst)
        if Path(dst) == path:
            observed.append(path.read_bytes())

    monkeypatch.setattr(os, "replace", observe)
    with pytest.raises(TransactionRevertError):
        revert_transaction(receipt.txn_id, search_root=tmp_path)
    assert observed == []


def test_late_edit_survives_failed_append(tmp_path, monkeypatch):
    path = tmp_path / "data.csv"
    path.write_bytes(SOURCE)
    protected = SOURCE.replace(b"30", b"31")

    def intervene(*args, **kwargs):
        path.write_bytes(protected)
        raise OSError("injected event failure")

    monkeypatch.setattr("dataforge.engine.repair.append_applied_event", intervene)
    with pytest.raises((OSError, RuntimeError)):
        change(path)
    assert path.read_bytes() == protected
