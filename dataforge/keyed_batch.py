"""Plan owner-specified CSV changes against a single immutable input snapshot."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from dataforge.approved_batch import ApprovedBatch, ApprovedEdit
from dataforge.transactions.files import fsync_parent_directory


class KeyedChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    where: dict[str, str] = Field(min_length=1, max_length=1)
    column: str = Field(min_length=1)
    expected_old_value: str
    new_value: str


class KeyedReview(BaseModel):
    """A saved keyed review and the exact positional batch it authorizes."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["keyed_review_v1"] = "keyed_review_v1"
    review_id: str = Field(max_length=100)
    changes: list[KeyedChange]
    batch: ApprovedBatch

    def verified_batch(self) -> ApprovedBatch:
        """Rebuild the authorized operation from the current snapshot and keyed intent."""
        expected = _compile_batch(
            Path(self.batch.target),
            self.changes,
            review_id=_bound_review_id(self.changes, self.review_id),
        )
        if expected != self.batch:
            raise ValueError(
                "The keyed review or its source snapshot changed. Create a fresh plan."
            )
        return expected


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for name, value in pairs:
        if name in fields:
            raise ValueError(f"Duplicate JSON field {name!r}.")
        fields[name] = value
    return fields


def plan_keyed_batch(
    source: Path, changes: Path, *, review_id: str = "", keyed_review: bool = False
) -> tuple[ApprovedBatch | KeyedReview, list[KeyedChange]]:
    """Compile a keyed request into a positional batch or a saved review of that batch."""
    items = TypeAdapter(list[KeyedChange]).validate_python(
        json.loads(changes.read_bytes(), object_pairs_hook=_unique_fields)
    )
    if keyed_review:
        batch = _compile_batch(source, items, review_id=_bound_review_id(items, review_id))
        return KeyedReview(review_id=review_id, changes=items, batch=batch), items
    return _compile_batch(source, items, review_id=review_id), items


def _bound_review_id(items: list[KeyedChange], review_id: str) -> str:
    intent = {"review_id": review_id, "changes": [item.model_dump(mode="json") for item in items]}
    canonical = json.dumps(intent, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "keyed_review_v1:" + hashlib.sha256(canonical).hexdigest()


def read_keyed_review(payload: bytes) -> KeyedReview:
    """Read the private review, rejecting ambiguous JSON before binding its contents."""
    return KeyedReview.model_validate(json.loads(payload, object_pairs_hook=_unique_fields))


def _compile_batch(source: Path, items: list[KeyedChange], *, review_id: str) -> ApprovedBatch:
    if not items:
        raise ValueError("Supply at least one keyed change.")
    key_name = next(iter(items[0].where))
    if not key_name or any(set(item.where) != {key_name} for item in items):
        raise ValueError("Every change must use the same named key column.")
    if any(item.column == key_name for item in items):
        raise ValueError("The correction cannot edit the identity column.")

    target = source.resolve(strict=True)
    snapshot = target.read_bytes()
    reader = csv.reader(io.StringIO(snapshot.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    if not header or "" in header or len(header) != len(set(header)):
        raise ValueError("Expected unique, nonempty CSV column names.")
    positions = {name: i for i, name in enumerate(header)}
    if key_name not in positions or any(item.column not in positions for item in items):
        raise ValueError("A requested column or identity column is missing from the CSV.")
    key_position = positions[key_name]
    requested = {item.where[key_name] for item in items}
    matches: dict[str, tuple[int, list[str]]] = {}
    seen: set[str] = set()
    for index, row in enumerate(reader):
        if len(row) != len(header):
            raise ValueError(f"CSV data row {index} has the wrong number of fields.")
        key = row[key_position]
        if not key or key in seen:
            raise ValueError(f"Empty or repeated identity in {key_name!r} at data row {index}.")
        seen.add(key)
        if key in requested:
            matches[key] = index, row

    edits = []
    for item in items:
        key = item.where[key_name]
        if key not in matches:
            raise ValueError(f"Missing record for {key_name}={key!r}.")
        index, row = matches[key]
        if row[positions[item.column]] != item.expected_old_value:
            raise ValueError(f"Stale expected value for {key_name}={key!r}, {item.column!r}.")
        edits.append(
            ApprovedEdit(
                row=index,
                column=item.column,
                old_value=item.expected_old_value,
                new_value=item.new_value,
            )
        )
    return ApprovedBatch(
        backend="csv",
        review_id=review_id,
        target=str(target),
        source_sha256=hashlib.sha256(snapshot).hexdigest(),
        edits=tuple(edits),
    )


def save_new_plan(path: Path, plan: ApprovedBatch | KeyedReview) -> None:
    """Publish complete private plan bytes only if the output name is unused."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".batch-")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(plan.model_dump_json(indent=2).encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
        fsync_parent_directory(path)
    finally:
        temporary.unlink(missing_ok=True)
