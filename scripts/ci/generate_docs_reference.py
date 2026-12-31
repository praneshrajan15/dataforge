"""Generate marked reference tables in docs/docs/reference.md and docs/docs/detectors.md.

Uses only the Python standard library (ast, json, re, tomllib) with zero subprocesses and
zero imports from dataforge or optional dependencies, so it runs quickly in minimal Python
environments.

Managed marker regions:
- docs/docs/reference.md:
    <!-- GEN:VERSION:START --> .. <!-- GEN:VERSION:END -->
    <!-- GEN:CLI:START --> .. <!-- GEN:CLI:END -->
    <!-- GEN:NORMATIVE_CHECKS:START --> .. <!-- GEN:NORMATIVE_CHECKS:END -->
- docs/docs/detectors.md:
    <!-- GEN:DETECTORS:START --> .. <!-- GEN:DETECTORS:END -->
    <!-- GEN:AUTHORITY:START --> .. <!-- GEN:AUTHORITY:END -->

Usage:
    python scripts/ci/generate_docs_reference.py --write
    python scripts/ci/generate_docs_reference.py --check
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import re
import sys
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: Per-detector human descriptions for the generated detector table.
#: Totality is enforced against IssueTypeLiteral in dataforge/detectors/base.py so a new
#: issue type fails generation until described here.
DETECTOR_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "fd_violation": (
        "Functional dependency conflicts from schema metadata",
        "Align the dependent value when a strict majority exists",
    ),
    "missing_value": (
        "Empty or sentinel cells in a populated column",
        "Fill from a unanimous determinant group",
    ),
    "type_mismatch": (
        "Values that do not match the dominant column type",
        "Would blank a sentinel in a numeric column; removed from the allowlist 2026-08-25 after 156 flags and zero proposals across three corpora",
    ),
    "decimal_shift": (
        "Numeric values that appear off by powers of ten",
        "Removed on measurement: precision 0.0000 on three datasets, 263,428 false rewrites on an error-free table",
    ),
    "format_violation": (
        "Values whose shape departs from the column's dominant shape",
        "Detection-only, and now on measurement: its repairer produced 10,356 writes, repaired 0 real errors and corrupted 10,356 clean cells across four corpora",
    ),
    "categorical_normalization": (
        "Case and spacing variants of one category",
        "Detection-only. Its repairer passes both removal criteria yet stays withheld: 38% of its writes are harmful, because a majority vote over the column's own values tracks the corpus's corruption rate rather than the truth",
    ),
    "outlier": (
        "Numeric values far from the column's distribution",
        "Detection-only",
    ),
    "duplicate_row": (
        "Repeated rows",
        "Detection-only",
    ),
    "date_transposition": (
        "Dates whose day and month appear swapped",
        "Detection-only",
    ),
    "entity_consensus": (
        "Cells that disagree with other rows describing the same entity",
        "Detection-only",
    ),
    "semantic_domain_violation": (
        "Values outside an externally learned column domain",
        "Detection-only, and structurally so: no repairer exists, so it has no write path on any surface. Opt-in -- construct the detector explicitly with a fetched, hash-verified constraint artifact",
    ),
    "time_format_cruft": (
        "Time strings carrying formatting cruft around a substitutable time value",
        "Detection-only / review suggestion carrying a substitutable value rather than a shape mask; split out of `format_violation` on 2026-09-01",
    ),
}

#: Short summaries of each enforceable constraint kind for the write-authority table.
ENFORCEABLE_KIND_NOTES: dict[str, str] = {
    "columns": "Conditional on declared type being in `DISCRIMINATING_COLUMN_TYPES`",
    "primary_key_columns": "Declared primary key column (inert alone on the 14-attack corpus)",
    "accepted_values": "Closed allowed value set per column",
    "regex_constraints": "Regular-expression value constraint per column",
    "domain_bounds": "Numeric min/max range constraint per column",
    "functional_dependencies": "Determinant-to-dependent functional dependency",
    "not_null_columns": "Non-empty check only (weak: 9/14 discriminable attacks admitted alone)",
    "unique_columns": "Distinctness check only (weak: 10/14 discriminable attacks admitted alone)",
}


def _parse_module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _assigned_expr(tree: ast.Module, name: str) -> ast.expr:
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == name and node.value is not None:
                return node.value
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return node.value
    raise ValueError(f"Could not find module-level assignment for {name!r}")


def _eval_str_dict(expr: ast.expr) -> dict[str, str]:
    value = ast.literal_eval(expr)
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    ):
        raise ValueError("Expected dict[str, str]")
    return value


def _eval_str_set(expr: ast.expr) -> frozenset[str]:
    # Handle frozenset({...}) calls as well as set/tuple literals.
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id in {"frozenset", "set"}
        and len(expr.args) == 1
    ):
        value = ast.literal_eval(expr.args[0])
    else:
        value = ast.literal_eval(expr)
    if not isinstance(value, (set, frozenset, tuple, list)) or not all(
        isinstance(x, str) for x in value
    ):
        raise ValueError("Expected collection of strings")
    return frozenset(value)


def _eval_str_tuple(expr: ast.expr) -> tuple[str, ...]:
    value = ast.literal_eval(expr)
    if not isinstance(value, (tuple, list)) or not all(isinstance(x, str) for x in value):
        raise ValueError("Expected tuple/list of strings")
    return tuple(value)


def _read_literal_args(tree: ast.Module, name: str) -> tuple[str, ...]:
    expr = _assigned_expr(tree, name)
    if (
        isinstance(expr, ast.Subscript)
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "Literal"
        and isinstance(expr.slice, ast.Tuple)
    ):
        items: list[str] = []
        for elt in expr.slice.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                items.append(elt.value)
            else:
                raise ValueError(f"Non-string member in Literal {name!r}")
        return tuple(items)
    raise ValueError(f"{name!r} is not a Literal[...] tuple")


def _extract_version_info(root: Path) -> tuple[str, str]:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    return str(project["version"]), str(project["requires-python"])


def _extract_cli_entries(root: Path) -> list[tuple[str, str, str]]:
    tree = _parse_module(root / "dataforge" / "cli" / "__init__.py")
    commands = _eval_str_dict(_assigned_expr(tree, "_LAZY_COMMANDS"))
    groups = _eval_str_dict(_assigned_expr(tree, "_LAZY_GROUPS"))
    overlap = set(commands) & set(groups)
    if overlap:
        raise ValueError(f"CLI names appear in both commands and groups: {sorted(overlap)}")
    entries: list[tuple[str, str, str]] = []
    for name, target in commands.items():
        entries.append((name, "command", target))
    for name, target in groups.items():
        entries.append((name, "group", target))
    return sorted(entries, key=lambda item: item[0])


def _extract_support_map(root: Path) -> dict[str, dict[str, str]]:
    payload = json.loads((root / "docs" / "operator" / "support.json").read_text(encoding="utf-8"))
    mapping: dict[str, dict[str, str]] = {}
    for effect in payload["effects"]:
        for cmd in effect["commands"]:
            if cmd in mapping:
                raise ValueError(f"Command {cmd!r} appears in multiple support.json effects")
            mapping[str(cmd)] = {
                "effect": str(effect["id"]),
                "status": str(effect["status"]),
                "caller": str(effect["caller"]),
                "recovery": str(effect["recovery"]),
            }
    return mapping


def _repair_exit_helper_is_unused(root: Path) -> tuple[bool, bool]:
    """Return (helper_exists, is_unused) for _exit_code_for_result in dataforge/cli/repair.py."""
    tree = _parse_module(root / "dataforge" / "cli" / "repair.py")
    exists = False
    called = False
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_exit_code_for_result":
            exists = True
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_exit_code_for_result"
        ):
            called = True
    return exists, exists and not called


def _extract_vocabulary(root: Path) -> dict[str, object]:
    det_tree = _parse_module(root / "dataforge" / "detectors" / "base.py")
    issue_types = _read_literal_args(det_tree, "IssueTypeLiteral")

    vocab_tree = _parse_module(root / "dataforge" / "domain" / "vocabulary.py")
    checkable = _eval_str_set(_assigned_expr(vocab_tree, "CONSTRAINT_CHECKABLE_DETECTORS"))
    enforceable = _eval_str_set(_assigned_expr(vocab_tree, "ENFORCEABLE_CONSTRAINT_KINDS"))
    strong = _eval_str_set(_assigned_expr(vocab_tree, "STRONG_AUTHORITY_CONSTRAINT_KINDS"))
    weak = _eval_str_set(_assigned_expr(vocab_tree, "WEAK_AUTHORITY_CONSTRAINT_KINDS"))
    unenforceable = _eval_str_dict(_assigned_expr(vocab_tree, "UNENFORCEABLE_CONSTRAINT_KINDS"))

    enc_int = _eval_str_set(_assigned_expr(vocab_tree, "ENCODABLE_INT_TYPES"))
    enc_float = _eval_str_set(_assigned_expr(vocab_tree, "ENCODABLE_FLOAT_TYPES"))
    enc_str = _eval_str_set(_assigned_expr(vocab_tree, "ENCODABLE_STR_TYPES"))
    non_disc = _eval_str_set(_assigned_expr(vocab_tree, "NON_DISCRIMINATING_COLUMN_TYPES"))
    disc_types = (enc_int | enc_float | enc_str) - non_disc

    if strong | weak != enforceable or not strong.isdisjoint(weak):
        raise ValueError(
            "Strong/weak authority kinds do not partition ENFORCEABLE_CONSTRAINT_KINDS"
        )

    return {
        "issue_types": issue_types,
        "checkable": checkable,
        "enforceable": enforceable,
        "strong": strong,
        "weak": weak,
        "unenforceable": unenforceable,
        "disc_types": disc_types,
    }


def _extract_normative_checks(root: Path) -> list[tuple[str, str]]:
    att_tree = _parse_module(root / "dataforge" / "attestation" / "__init__.py")
    checks = _eval_str_tuple(_assigned_expr(att_tree, "NORMATIVE_CHECKS"))

    spec_text = (root / "specs" / "SPEC_repair_attestation.md").read_text(encoding="utf-8")
    open_marker = "**Normative.**"
    close_marker = "**Advisory.**"
    start = spec_text.find(open_marker)
    if start < 0:
        raise ValueError(f"Missing {open_marker!r} in specs/SPEC_repair_attestation.md")
    end = spec_text.find(close_marker, start)
    block = spec_text[start:] if end < 0 else spec_text[start:end]

    descriptions: dict[str, str] = {}
    current_name: str | None = None
    current_parts: list[str] = []
    item_re = re.compile(r"^\s*\d+\.\s+`([a-z_]+)`\s*-\s*(.*)$")
    for line in block.splitlines():
        match = item_re.match(line)
        if match:
            if current_name is not None:
                descriptions[current_name] = " ".join(current_parts)
            current_name = match.group(1)
            current_parts = [match.group(2).strip()]
        elif current_name is not None and line.strip() and not line.startswith("#"):
            current_parts.append(line.strip())
    if current_name is not None:
        descriptions[current_name] = " ".join(current_parts)

    missing = sorted(set(checks) - set(descriptions))
    extra = sorted(set(descriptions) - set(checks))
    if missing or extra:
        raise ValueError(
            f"NORMATIVE_CHECKS and SPEC section 7 disagree: missing={missing}, extra={extra}"
        )

    result: list[tuple[str, str]] = []
    for name in checks:
        summary = descriptions[name]
        # Keep the concise first sentence (up to the first sentence-ending period outside backticks/code).
        summary = re.sub(r"\s+", " ", summary).strip()
        summary = _first_sentence(summary)
        result.append((name, summary.replace("|", "\\|")))
    return result


def _first_sentence(text: str) -> str:
    # Split on '. ' when not inside backticks, keeping the trailing period.
    in_code = False
    for idx, ch in enumerate(text):
        if ch == "`":
            in_code = not in_code
        elif ch == "." and not in_code and idx + 1 < len(text) and text[idx + 1] == " ":
            return text[: idx + 1]
    return text


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _render_version_block(root: Path) -> str:
    version, req_python = _extract_version_info(root)
    return (
        f"DataForge `{version}` requires Python `{req_python}` (declared in `pyproject.toml`).\n"
        "The core package is intentionally separate from playground, training, and model-demo "
        "dependencies."
    )


def _render_cli_block(root: Path) -> str:
    cli_entries = _extract_cli_entries(root)
    support_map = _extract_support_map(root)
    cli_names = {name for name, _kind, _target in cli_entries}
    missing = sorted(cli_names - set(support_map))
    extra = sorted(set(support_map) - cli_names)
    if missing or extra:
        raise ValueError(
            f"CLI commands and docs/operator/support.json disagree: missing={missing}, extra={extra}"
        )

    lines = [
        f"All **{len(cli_entries)}** registered CLI entrypoints "
        f"(derived from `dataforge/cli/__init__.py` and `docs/operator/support.json`):",
        "",
        "| Command | Kind | Status | Edition / Effect | Caller summary | Recovery |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, kind, _target in cli_entries:
        meta = support_map[name]
        lines.append(
            f"| `dataforge {name}` | {kind} | `{meta['status']}` | `{meta['effect']}` | "
            f"{_escape_cell(meta['caller'])} | {_escape_cell(meta['recovery'])} |"
        )

    helper_exists, helper_unused = _repair_exit_helper_is_unused(root)
    lines.extend(
        [
            "",
            "**`dataforge repair` exit codes (observed runtime behavior in `dataforge/cli/repair.py`):**",
            "",
            "- `0` — fixes were produced (dry-run or applied).",
            "- `1` — no fixes were produced (clean input, held/refused fixes, or `--apply` where `not result.receipt.applied`, including non-JSON `--apply` even if `result.fixes` is non-empty).",
            "- `2` — usage, argument, validation, or non-apply runtime error.",
        ]
    )
    if helper_exists and helper_unused:
        lines.append(
            "- Note: `dataforge/cli/repair.py` also defines `_exit_code_for_result` (which documents `0=fixes, 1=clean, 3=held/refused`), but that helper is currently **unused** by the CLI handlers."
        )
    return "\n".join(lines)


def _render_normative_checks_block(root: Path) -> str:
    checks = _extract_normative_checks(root)
    lines = [
        f"All **{len(checks)}** normative attestation checks "
        f"(derived from `dataforge/attestation/__init__.py::NORMATIVE_CHECKS` and "
        f"`specs/SPEC_repair_attestation.md` §7):",
        "",
        "| # | Check | Summary |",
        "| --- | --- | --- |",
    ]
    for idx, (name, summary) in enumerate(checks, start=1):
        lines.append(f"| {idx} | `{name}` | {summary} |")
    return "\n".join(lines)


def _render_detectors_block(root: Path) -> str:
    vocab = _extract_vocabulary(root)
    issue_types = vocab["issue_types"]
    checkable = vocab["checkable"]
    assert isinstance(issue_types, tuple)
    assert isinstance(checkable, frozenset)

    missing = sorted(set(issue_types) - set(DETECTOR_DESCRIPTIONS))
    extra = sorted(set(DETECTOR_DESCRIPTIONS) - set(issue_types))
    if missing or extra:
        raise ValueError(
            f"IssueTypeLiteral and DETECTOR_DESCRIPTIONS disagree: missing={missing}, extra={extra}"
        )

    lines = [
        "| Detector | Finds | May auto-apply | Repair, when permitted |",
        "| --- | --- | --- | --- |",
    ]
    for issue_type in issue_types:
        finds, repair_note = DETECTOR_DESCRIPTIONS[issue_type]
        may_write = "**yes**, declared FD only" if issue_type in checkable else "no"
        lines.append(f"| `{issue_type}` | {finds} | {may_write} | {repair_note} |")
    return "\n".join(lines)


def _render_authority_block(root: Path) -> str:
    vocab = _extract_vocabulary(root)
    enforceable = vocab["enforceable"]
    strong = vocab["strong"]
    weak = vocab["weak"]
    unenforceable = vocab["unenforceable"]
    disc_types = vocab["disc_types"]
    assert isinstance(enforceable, frozenset)
    assert isinstance(strong, frozenset)
    assert isinstance(weak, frozenset)
    assert isinstance(unenforceable, dict)
    assert isinstance(disc_types, frozenset)

    missing_notes = sorted(enforceable - set(ENFORCEABLE_KIND_NOTES))
    extra_notes = sorted(set(ENFORCEABLE_KIND_NOTES) - enforceable)
    if missing_notes or extra_notes:
        raise ValueError(
            f"ENFORCEABLE_CONSTRAINT_KINDS and ENFORCEABLE_KIND_NOTES disagree: "
            f"missing={missing_notes}, extra={extra_notes}"
        )

    lines = [
        "Derived from `dataforge/domain/vocabulary.py`:",
        "",
        "| Constraint kind | Confers write authority | Tier | Summary |",
        "| --- | --- | --- | --- |",
    ]
    for kind in sorted(strong):
        lines.append(f"| `{kind}` | **yes** | strong | {ENFORCEABLE_KIND_NOTES[kind]} |")
    for kind in sorted(weak):
        lines.append(f"| `{kind}` | **yes** | weak | {ENFORCEABLE_KIND_NOTES[kind]} |")
    for kind in sorted(unenforceable):
        reason = _first_sentence(re.sub(r"\s+", " ", unenforceable[kind]).strip())
        lines.append(f"| `{kind}` | no | unenforceable | {_escape_cell(reason)} |")

    disc_list = ", ".join(f"`{t}`" for t in sorted(disc_types))
    lines.extend(
        [
            "",
            f"Declared column types conferring authority (`DISCRIMINATING_COLUMN_TYPES`): {disc_list}. "
            "All other spellings (including `str`, `string`, `date`, `datetime`, `bool`, and unknown names) confer no write authority.",
        ]
    )
    return "\n".join(lines)


def _replace_region(text: str, marker: str, body: str, path: Path) -> str:
    start_tag = f"<!-- GEN:{marker}:START -->"
    end_tag = f"<!-- GEN:{marker}:END -->"
    start = text.find(start_tag)
    end = text.find(end_tag)
    if start < 0 or end < 0 or end < start:
        raise ValueError(f"{path}: missing or malformed marker region {start_tag} .. {end_tag}")
    eol = "\r\n" if "\r\n" in text else "\n"
    normalized_body = body.replace("\r\n", "\n").replace("\n", eol)
    return f"{text[: start + len(start_tag)]}{eol}{normalized_body}{eol}{text[end:]}"


def _targets(root: Path) -> dict[Path, list[tuple[str, str]]]:
    return {
        root / "docs" / "docs" / "reference.md": [
            ("VERSION", _render_version_block(root)),
            ("CLI", _render_cli_block(root)),
            ("NORMATIVE_CHECKS", _render_normative_checks_block(root)),
        ],
        root / "docs" / "docs" / "detectors.md": [
            ("DETECTORS", _render_detectors_block(root)),
            ("AUTHORITY", _render_authority_block(root)),
        ],
    }


def _format_diff(rel: str, original: str, rendered: str, max_lines: int = 15) -> str:
    diff_lines = list(
        difflib.unified_diff(
            original.splitlines(),
            rendered.splitlines(),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
            n=1,
            lineterm="",
        )
    )
    if not diff_lines:
        return "    (line-ending difference only)"
    if len(diff_lines) > max_lines:
        omitted = len(diff_lines) - max_lines
        diff_lines = [*diff_lines[:max_lines], f"... ({omitted} more diff line(s) omitted)"]
    return "\n".join(f"    {line}" for line in diff_lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Fail if generated blocks are stale.")
    mode.add_argument("--write", action="store_true", help="Regenerate marked doc regions.")
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT, help="Repository root.")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    stale: list[tuple[str, str]] = []
    updated: list[str] = []
    try:
        targets = _targets(root)
        for path, regions in targets.items():
            original = path.read_bytes().decode("utf-8")
            rendered = original
            for marker, body in regions:
                rendered = _replace_region(rendered, marker, body, path)
            if rendered != original:
                rel = path.relative_to(root).as_posix()
                if args.write:
                    path.write_bytes(rendered.encode("utf-8"))
                    updated.append(rel)
                else:
                    stale.append((rel, _format_diff(rel, original, rendered)))
    except ValueError as exc:
        label = "check" if args.check else "generation"
        print(f"Generated docs reference {label} FAILED: {exc}", file=sys.stderr)
        return 1

    if args.write:
        if updated:
            print(f"Updated generated docs reference regions in: {', '.join(updated)}")
        else:
            print("Generated docs reference regions already up to date.")
        return 0

    if stale:
        details = "\n".join(f"  - {rel}\n{diff}" for rel, diff in stale)
        print(
            "Generated docs reference check FAILED. Stale files:\n"
            + details
            + "\nRun: python scripts/ci/generate_docs_reference.py --write",
            file=sys.stderr,
        )
        return 1
    print("Generated docs reference regions are current (reference.md, detectors.md).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
