"""Shared helpers for DataForge CLI commands."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any, cast

import typer
import yaml
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent

from dataforge.limits import enforce_read_within_limits
from dataforge.table import Table
from dataforge.table import read_csv as read_table_csv
from dataforge.verifier.schema import (
    AcceptedValues,
    AggregateDependency,
    AggregateLiteral,
    DomainBound,
    FunctionalDependency,
    RegexConstraint,
    RelationshipConstraint,
    Schema,
)

# Schema rules need only a few levels; keep composition and raw consumers well
# below Python's recursion limit even when optional metadata is present.
_MAX_SCHEMA_DEPTH = 32

_PACKAGED_DEMO_FIXTURES = {
    "fixtures/hospital_10rows.csv": "fixtures/hospital_10rows.csv",
    "fixtures/hospital_schema.yaml": "fixtures/hospital_schema.yaml",
}


def resolve_cli_path(path: Path) -> Path:
    """Resolve a user path, including DataForge's packaged demo fixture aliases."""
    if path.exists():
        return path

    normalized = path.as_posix().replace("\\", "/").lstrip("./")
    packaged_name = _PACKAGED_DEMO_FIXTURES.get(normalized)
    if packaged_name is None:
        return path

    fixture = resources.files("dataforge").joinpath(packaged_name)
    if not fixture.is_file():
        return path
    return Path(str(fixture))


def _schema_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise typer.BadParameter(f"Schema {field} must be a string.")
    return value


def _schema_column_type(value: object) -> str:
    """Read a declared column type from a string or a nested `{type: ...}` mapping.

    Existing decision-table fixtures declare `age: {type: integer}`. Lists and other
    containers remain rejected so a schema cannot smuggle a non-scalar type payload.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and set(value) <= {"type"}:
        nested_type = value.get("type")
        if isinstance(nested_type, str):
            return nested_type
    raise typer.BadParameter("Schema column type must be a string.")


def _accepted_value_text(value: object) -> str:
    # YAML resolves unquoted values such as numbers, booleans and dates. Keep
    # their existing text representation, but never stringify containers.
    if value is None or isinstance(value, (str, bool, int, float, bytes, date)):
        return str(value)
    raise typer.BadParameter("Schema accepted_values entries must be scalars.")


def schema_from_mapping(raw_mapping: object) -> Schema:
    """Build a Schema from a raw YAML mapping-like payload.

    Args:
        raw_mapping: Untrusted YAML-decoded value.

    Returns:
        Parsed Schema object.

    Raises:
        typer.BadParameter: If the payload is not a mapping or a text field has an invalid type.
    """
    if raw_mapping is None:
        mapping: dict[str, object] = {}
    elif isinstance(raw_mapping, dict):
        mapping = raw_mapping
    else:
        raise typer.BadParameter("Schema payload must be a YAML mapping.")

    columns: dict[str, str] = {}
    raw_columns = mapping.get("columns", {})
    if isinstance(raw_columns, dict):
        columns = {
            _schema_text(key, "column name"): _schema_column_type(value)
            for key, value in raw_columns.items()
        }

    fds: list[FunctionalDependency] = []
    raw_fds = mapping.get("functional_dependencies", [])
    if isinstance(raw_fds, list):
        for raw_fd in raw_fds:
            if not isinstance(raw_fd, dict):
                continue
            raw_determinant = raw_fd.get("determinant", [])
            determinant_values = (
                tuple(
                    _schema_text(value, "functional_dependencies.determinant")
                    for value in raw_determinant
                )
                if isinstance(raw_determinant, Iterable)
                and not isinstance(raw_determinant, (str, bytes))
                else ()
            )
            fds.append(
                FunctionalDependency(
                    determinant=determinant_values,
                    dependent=_schema_text(
                        raw_fd.get("dependent", ""), "functional_dependencies.dependent"
                    ),
                )
            )

    raw_pii_columns = mapping.get("pii_columns", [])
    pii_columns = (
        frozenset(_schema_text(value, "pii_columns") for value in raw_pii_columns)
        if isinstance(raw_pii_columns, Iterable) and not isinstance(raw_pii_columns, (str, bytes))
        else frozenset()
    )
    raw_primary_key_columns = mapping.get("primary_key_columns", [])
    primary_key_columns = (
        frozenset(_schema_text(value, "primary_key_columns") for value in raw_primary_key_columns)
        if isinstance(raw_primary_key_columns, Iterable)
        and not isinstance(raw_primary_key_columns, (str, bytes))
        else frozenset()
    )
    raw_not_null_columns = mapping.get("not_null_columns", [])
    not_null_columns = (
        frozenset(_schema_text(value, "not_null_columns") for value in raw_not_null_columns)
        if isinstance(raw_not_null_columns, Iterable)
        and not isinstance(raw_not_null_columns, (str, bytes))
        else frozenset()
    )
    raw_unique_columns = mapping.get("unique_columns", [])
    unique_columns = (
        frozenset(_schema_text(value, "unique_columns") for value in raw_unique_columns)
        if isinstance(raw_unique_columns, Iterable)
        and not isinstance(raw_unique_columns, (str, bytes))
        else frozenset()
    )

    accepted_values: list[AcceptedValues] = []
    raw_accepted_values = mapping.get("accepted_values", {})
    if isinstance(raw_accepted_values, dict):
        for column, values in raw_accepted_values.items():
            if isinstance(values, Iterable) and not isinstance(values, (str, bytes)):
                accepted_values.append(
                    AcceptedValues(
                        column=_schema_text(column, "accepted_values.column"),
                        values=tuple(_accepted_value_text(value) for value in values),
                    )
                )
    elif isinstance(raw_accepted_values, list):
        for raw_rule in raw_accepted_values:
            if not isinstance(raw_rule, dict):
                continue
            raw_values = raw_rule.get("values", [])
            if isinstance(raw_values, Iterable) and not isinstance(raw_values, (str, bytes)):
                accepted_values.append(
                    AcceptedValues(
                        column=_schema_text(raw_rule.get("column", ""), "accepted_values.column"),
                        values=tuple(_accepted_value_text(value) for value in raw_values),
                    )
                )

    regex_constraints: list[RegexConstraint] = []
    raw_regex_constraints = mapping.get("regex_constraints", {})
    if isinstance(raw_regex_constraints, dict):
        for column, pattern in raw_regex_constraints.items():
            regex_constraints.append(
                RegexConstraint(
                    column=_schema_text(column, "regex_constraints.column"),
                    pattern=_schema_text(pattern, "regex_constraints.pattern"),
                )
            )
    elif isinstance(raw_regex_constraints, list):
        for raw_rule in raw_regex_constraints:
            if isinstance(raw_rule, dict):
                regex_constraints.append(
                    RegexConstraint(
                        column=_schema_text(raw_rule.get("column", ""), "regex_constraints.column"),
                        pattern=_schema_text(
                            raw_rule.get("pattern", ""), "regex_constraints.pattern"
                        ),
                    )
                )

    relationships: list[RelationshipConstraint] = []
    raw_relationships = mapping.get("relationships", [])
    if isinstance(raw_relationships, list):
        for raw_rule in raw_relationships:
            if not isinstance(raw_rule, dict):
                continue
            relationships.append(
                RelationshipConstraint(
                    column=_schema_text(raw_rule.get("column", ""), "relationships.column"),
                    reference=_schema_text(
                        raw_rule.get("reference", ""), "relationships.reference"
                    ),
                    reference_column=_schema_text(
                        raw_rule.get("reference_column", ""), "relationships.reference_column"
                    ),
                )
            )

    bounds: list[DomainBound] = []
    raw_bounds = mapping.get("domain_bounds", {})
    if isinstance(raw_bounds, dict):
        for column, bound_payload in raw_bounds.items():
            if not isinstance(bound_payload, dict):
                continue
            min_raw = bound_payload.get("min", bound_payload.get("min_value"))
            max_raw = bound_payload.get("max", bound_payload.get("max_value"))
            bounds.append(
                DomainBound(
                    column=_schema_text(column, "domain_bounds.column"),
                    min_value=float(min_raw) if min_raw is not None else None,
                    max_value=float(max_raw) if max_raw is not None else None,
                    inclusive_min=bool(bound_payload.get("inclusive_min", True)),
                    inclusive_max=bool(bound_payload.get("inclusive_max", True)),
                )
            )
    elif isinstance(raw_bounds, list):
        for bound_payload in raw_bounds:
            if not isinstance(bound_payload, dict):
                continue
            min_raw = bound_payload.get("min", bound_payload.get("min_value"))
            max_raw = bound_payload.get("max", bound_payload.get("max_value"))
            bounds.append(
                DomainBound(
                    column=_schema_text(bound_payload.get("column", ""), "domain_bounds.column"),
                    min_value=float(min_raw) if min_raw is not None else None,
                    max_value=float(max_raw) if max_raw is not None else None,
                    inclusive_min=bool(bound_payload.get("inclusive_min", True)),
                    inclusive_max=bool(bound_payload.get("inclusive_max", True)),
                )
            )

    aggregate_dependencies: list[AggregateDependency] = []
    raw_aggregates = mapping.get("aggregate_dependencies", [])
    if isinstance(raw_aggregates, list):
        for raw_dependency in raw_aggregates:
            if not isinstance(raw_dependency, dict):
                continue
            raw_aggregate = _schema_text(
                raw_dependency.get("aggregate", ""), "aggregate_dependencies.aggregate"
            ).lower()
            if raw_aggregate not in {"sum", "avg"}:
                continue
            raw_group_by = raw_dependency.get("group_by", [])
            group_by = (
                tuple(
                    _schema_text(value, "aggregate_dependencies.group_by") for value in raw_group_by
                )
                if isinstance(raw_group_by, Iterable) and not isinstance(raw_group_by, (str, bytes))
                else ()
            )
            aggregate_dependencies.append(
                AggregateDependency(
                    source_column=_schema_text(
                        raw_dependency.get("source_column", ""),
                        "aggregate_dependencies.source_column",
                    ),
                    aggregate=cast(AggregateLiteral, raw_aggregate),
                    target_column=_schema_text(
                        raw_dependency.get("target_column", ""),
                        "aggregate_dependencies.target_column",
                    ),
                    group_by=group_by,
                )
            )

    return Schema(
        columns=columns,
        functional_dependencies=tuple(fds),
        pii_columns=pii_columns,
        primary_key_columns=primary_key_columns,
        not_null_columns=not_null_columns,
        unique_columns=unique_columns,
        accepted_values=tuple(accepted_values),
        regex_constraints=tuple(regex_constraints),
        relationships=tuple(relationships),
        domain_bounds=tuple(bounds),
        aggregate_dependencies=tuple(aggregate_dependencies),
    )


def schema_to_mapping(schema: Schema) -> dict[str, Any]:
    """Project a ``Schema`` into a YAML/JSON-serialisable mapping that round-trips
    through :func:`schema_from_mapping`."""
    from dataforge.domain.premise import premise_to_canonical

    mapping = dict(premise_to_canonical(schema))
    mapping.pop("premise_format", None)
    return mapping


def _read_schema_yaml(schema_path: Path) -> object:
    source = schema_path.read_text(encoding="utf-8")
    depth = 0
    # Check events before SafeLoader composes and constructs the document.
    # Aliases can amplify later work even in fields only used as raw evidence.
    for event in yaml.parse(source, Loader=yaml.SafeLoader):
        if isinstance(event, AliasEvent):
            raise yaml.YAMLError("YAML aliases are not supported in schema files.")
        if isinstance(event, CollectionStartEvent):
            depth += 1
            if depth > _MAX_SCHEMA_DEPTH:
                raise yaml.YAMLError(f"Schema nesting exceeds {_MAX_SCHEMA_DEPTH} levels.")
        elif isinstance(event, CollectionEndEvent):
            depth -= 1
    return yaml.safe_load(source)


def load_schema(schema_path: Path) -> Schema:
    """Load a Schema from a YAML file.

    Schema files may be YAML or JSON and cannot use YAML aliases or exceed
    32 levels of collection nesting. Quote names and other text fields if
    YAML would otherwise resolve them as non-string scalars.

    Args:
        schema_path: Path to the YAML schema file.

    Returns:
        Parsed Schema object.

    Raises:
        typer.BadParameter: If the schema file is malformed or unreadable.
    """
    try:
        raw = _read_schema_yaml(schema_path)
    except OSError as exc:
        raise typer.BadParameter(f"Could not read schema file '{schema_path}': {exc}") from exc
    except (UnicodeError, yaml.YAMLError) as exc:
        raise typer.BadParameter(f"Invalid schema file '{schema_path}': {exc}") from exc

    if raw is not None and not isinstance(raw, dict):
        raise typer.BadParameter(f"Schema file '{schema_path}' must be a YAML mapping.")
    return schema_from_mapping(raw)


def load_schema_mapping(schema_path: Path) -> dict[str, Any] | None:
    """Return a schema file's raw mapping, for embedding in an attestation.

    ``Schema`` is a dataclass with set-valued fields and no JSON projection, so an
    attestation cannot embed it by serializing the parsed object without inventing a wire
    format -- and putting an unreviewed format on the critical path of a normative artifact
    is not a trade worth making. What the attestation needs is *the operator's own declared
    premise*, which is exactly what this file already is.

    Embedding it in full is deliberate and matches the reasoning in
    ``dataforge/attestation``: "a digest and an id list are dangling pointers". A verifier
    holding the attestation must be able to read the constraints a fix was proven against
    without fetching anything, which is what makes verification work offline with no schema.

    Applies the same YAML alias and nesting checks as :func:`load_schema`.
    Returns ``None`` for an unreadable, malformed or unsupported file rather than raising: the caller is
    attaching optional evidence to a completed repair, not validating input.
    """
    try:
        raw = _read_schema_yaml(schema_path)
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    return raw if isinstance(raw, dict) else None


def read_csv(path: Path) -> Table:
    """Read a CSV using conservative string-preserving defaults.

    Refuses, rather than being OOM-killed, when the frame is estimated not to fit in available
    memory -- see :mod:`dataforge.limits`. The check lives at this CLI boundary rather than in
    :func:`dataforge.table.read_csv` on purpose: this is where user-supplied input enters, so a
    refusal here becomes a named reason and an exit code, while a hard limit inside the library
    primitive would also fire on frames the engine builds for itself.

    Args:
        path: CSV path.

    Returns:
        A string-preserving DataForge table.

    Raises:
        InputTooLargeError: When the estimated frame exceeds the memory limit.
    """
    enforce_read_within_limits(path)
    return read_table_csv(path)
