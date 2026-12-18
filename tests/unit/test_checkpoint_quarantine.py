"""Untrusted metadata must not reach a model loader, including through a warm cache."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from dataforge.agent.backends import local


@pytest.mark.parametrize("name", ["synthetic/model", "../outside", "weights.index.json"])
def test_block_before_any_lookup(name, monkeypatch):
    loader = Mock()
    fake = SimpleNamespace(AutoTokenizer=loader, AutoModelForCausalLM=loader)
    monkeypatch.setitem(sys.modules, "transformers", fake)
    monkeypatch.setitem(local._MODEL_CACHE, name, (loader, loader, "cpu"))
    with pytest.raises(RuntimeError, match="Checkpoint loading is blocked"):
        local.build_local_completion(name)
    assert loader.mock_calls == []
