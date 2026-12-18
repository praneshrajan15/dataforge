"""Reject ambiguous object fields before a typed decoder can discard duplicates."""

from __future__ import annotations

import json
from typing import Any, Self

from pydantic import BaseModel


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("Duplicate JSON field.")
    return fields


def decode(payload: str | bytes | bytearray) -> Any:
    return json.loads(payload, object_pairs_hook=_unique)


class Instruction(BaseModel):
    """Preserve Pydantic JSON semantics for paths and tuples after checking object keys."""

    @classmethod
    def model_validate_json(cls, json_data: str | bytes | bytearray, **kwargs: Any) -> Self:
        decode(json_data)
        return super().model_validate_json(json_data, **kwargs)
