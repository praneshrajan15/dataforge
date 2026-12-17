"""Rebuild the exact batch from the business identity at approval time."""

import json
from pathlib import Path

import pytest

from dataforge.keyed_batch import KeyedReview, plan_keyed_batch, read_keyed_review, save_new_plan


def test_ambiguous_or_changed_keyed_intent_is_held(tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    changes = tmp_path / "changes.json"
    source.write_bytes(b"id,net\n004,10\n4,10\n")
    item = {"where": {"id": "004"}, "column": "net", "expected_old_value": "10", "new_value": "11"}
    changes.write_text(json.dumps([item]), encoding="utf-8")
    plan, _ = plan_keyed_batch(source, changes, review_id="r1", keyed_review=True)
    assert isinstance(plan, KeyedReview)
    saved = tmp_path / "plan.json"
    save_new_plan(saved, plan)
    with pytest.raises(FileExistsError):
        save_new_plan(saved, plan)
    payload = saved.read_bytes()
    assert read_keyed_review(payload).verified_batch() == plan.batch
    with pytest.raises(ValueError):
        read_keyed_review(b'{"changes":[],' + payload[1:])
    with pytest.raises(ValueError):
        read_keyed_review(payload.replace(b'"004"', b'"4"')).verified_batch()
    source.write_bytes(b"id,net\n4,10\n004,10\n")
    with pytest.raises(ValueError):
        plan.verified_batch()
    source.write_bytes(b"id,net\n004,10\n004,10\n")
    with pytest.raises(ValueError):
        plan_keyed_batch(source, changes, review_id="r1", keyed_review=True)
