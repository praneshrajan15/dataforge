"""Repository-wide documentation hygiene gate (stdlib-only, zero subprocesses).

Checks:
1. Relative Markdown links and `#anchor` fragments across live documentation files.
2. Banned live-doc patterns (local user paths, deprecated GitHub handle, removed schema
   URL host, legacy `data_quality_env` editable installs), excluding explicitly historical
   documents (`DECISIONS.md`, `CHANGELOG.md`, `archive/`, `docs/trust/`,
   `documentation/01_sources/`, `eval/results/`).
3. `specs/*.md` metadata presence (`Owner:` / `Status:`) reported as non-fatal warnings.
4. `AGENTS.md`, `CLAUDE.md`, and `llms.txt` local file-path references (except explicitly
   optional `DATAFORGE.local.md`).

Usage:
    python scripts/ci/doc_hygiene.py --check
    python scripts/ci/doc_hygiene.py --check --root <dir>
    python scripts/ci/doc_hygiene.py --self-test
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        "node_modules",
        "dist",
        "test-results",
        "playwright-report",
        "archive",
    }
)
SKIP_PREFIXES = (
    "documentation/01_sources/",
    "archive/",
    "eval/results/",
)
HISTORICAL_PREFIXES = (
    "archive/",
    "docs/trust/",
    "documentation/01_sources/",
    "eval/results/",
)
HISTORICAL_FILES = frozenset({"DECISIONS.md", "CHANGELOG.md"})

OPTIONAL_LOCAL_PATHS = frozenset({"DATAFORGE.local.md"})

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_ANCHOR_TAG_RE = re.compile(r"""<a\s+[^>]*(?:id|name)=["']([^"']+)["']""", re.IGNORECASE)
_CUSTOM_ID_RE = re.compile(r"\s*\{#([^}\s]+)\}\s*$")
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")

_BANNED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("local Windows user path", re.compile(r"[Cc]:[\\/]Users[\\/]")),
    ("local file URI", re.compile(r"file:///c:/", re.IGNORECASE)),
    (
        "Snowflake personal workspace URI",
        re.compile(r"snow://workspace/USER\$(?!<user>)[A-Za-z0-9_]*", re.IGNORECASE),
    ),
    ("deprecated GitHub handle", re.compile(r"Praneshrajan137", re.IGNORECASE)),
    ("removed schema domain URL", re.compile(r"dataforge\.dev/schemas/", re.IGNORECASE)),
    (
        "dead data_quality_env install",
        re.compile(
            r"""pip\s+install\s+-e\s+["']?\.\./data_quality_env|\bcd\s+data_quality_env\b"""
        ),
    ),
)

_PATH_EXTS = (".md", ".py", ".json", ".yaml", ".yml", ".toml", ".sh", ".mjs", ".js", ".ts", ".txt")
_ENTRY_DOCS = ("AGENTS.md", "CLAUDE.md", "llms.txt")


def _rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _is_skipped(rel: str, parts: tuple[str, ...]) -> bool:
    if any(part in SKIP_DIR_NAMES for part in parts):
        return True
    return any(rel.startswith(prefix) for prefix in SKIP_PREFIXES)


def _is_historical(rel: str) -> bool:
    if rel in HISTORICAL_FILES:
        return True
    return any(rel.startswith(prefix) for prefix in HISTORICAL_PREFIXES)


def _collect_docs(root: Path) -> list[Path]:
    found: dict[str, Path] = {}

    def add(path: Path) -> None:
        if not path.is_file():
            return
        rel = _rel_posix(path, root)
        if _is_skipped(rel, path.relative_to(root).parts):
            return
        found[rel] = path

    for p in root.glob("*.md"):
        add(p)
    add(root / "llms.txt")
    add(root / ".agents" / "skills" / "dataforge-verify" / "SKILL.md")
    cursor_rules = root / ".cursor" / "rules"
    if cursor_rules.is_dir():
        for p in cursor_rules.iterdir():
            add(p)
    for directory in (
        "docs",
        "specs",
        "packages",
        "dataforge-mcp",
        "playground",
        "playground-model",
    ):
        base = root / directory
        if base.is_dir():
            for p in base.rglob("*.md"):
                add(p)
    return [found[k] for k in sorted(found)]


def _strip_inline_markdown(text: str) -> str:
    text = _CUSTOM_ID_RE.sub("", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("`", "").replace("*", "").replace("_", " ")
    return text.strip()


def _slugify(text: str) -> str:
    # GitHub-compatible heading slug: lowercase, drop punctuation (keeping space, '-', '_', alnum), spaces -> '-'.
    cleaned = _strip_inline_markdown(text).lower()
    cleaned = re.sub(r"[^\w\s-]", "", cleaned, flags=re.UNICODE)
    return cleaned.strip().replace(" ", "-")


def _extract_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = token[0]
                fence_len = len(token)
            elif token[0] == fence_char and len(token) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        for tag in _ANCHOR_TAG_RE.finditer(line):
            anchors.add(tag.group(1).lower())
        heading = _HEADING_RE.match(line)
        if not heading:
            continue
        raw_title = heading.group(2)
        custom = _CUSTOM_ID_RE.search(raw_title)
        if custom:
            anchors.add(custom.group(1).lower())
        slug = _slugify(raw_title)
        if not slug:
            continue
        seen = counts.get(slug, 0)
        counts[slug] = seen + 1
        candidate = slug if seen == 0 else f"{slug}-{seen}"
        anchors.add(candidate)
        collapsed = re.sub(r"-{2,}", "-", candidate)
        anchors.add(collapsed)
    return anchors


def _iter_non_fenced_lines(text: str) -> list[tuple[int, str]]:
    result: list[tuple[int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for lineno, line in enumerate(text.splitlines(), start=1):
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = token[0]
                fence_len = len(token)
            elif token[0] == fence_char and len(token) >= fence_len:
                in_fence = False
            continue
        if not in_fence:
            result.append((lineno, line))
    return result


def _clean_link_target(raw: str) -> str:
    target = raw.strip()
    if target.startswith("<") and ">" in target:
        return target[1 : target.index(">")].strip()
    # Strip optional markdown link title (e.g. path "Title").
    parts = target.split(None, 1)
    return parts[0] if parts else ""


def _strip_inline_code(line: str) -> str:
    return _INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)


def _is_external_or_special(target: str) -> bool:
    if not target:
        return True
    if target.startswith("/"):
        # Site-root routes (e.g. /playground/, /docs/) are hosted URL paths, not relative files.
        return True
    return bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target))


def _check_links(
    doc: Path,
    text: str,
    root: Path,
    anchor_cache: dict[Path, set[str]],
) -> list[str]:
    errors: list[str] = []
    rel = _rel_posix(doc, root)
    for lineno, line in _iter_non_fenced_lines(text):
        scan_line = _strip_inline_code(line)
        for match in _MD_LINK_RE.finditer(scan_line):
            raw_target = _clean_link_target(match.group(1))
            if _is_external_or_special(raw_target):
                continue
            path_part, _, frag_part = raw_target.partition("#")
            path_part = urllib.parse.unquote(path_part)
            frag_part = urllib.parse.unquote(frag_part).lower()

            if not path_part:
                target_path = doc
            else:
                target_path = (doc.parent / path_part).resolve()
                if not target_path.exists():
                    errors.append(f"{rel}:{lineno}: broken relative link -> {raw_target}")
                    continue

            if frag_part and target_path.is_file() and target_path.suffix.lower() == ".md":
                if target_path not in anchor_cache:
                    anchor_cache[target_path] = _extract_anchors(
                        target_path.read_text(encoding="utf-8", errors="replace")
                    )
                if frag_part not in anchor_cache[target_path]:
                    errors.append(f"{rel}:{lineno}: broken anchor fragment -> {raw_target}")
    return errors


def _check_banned_patterns(doc: Path, text: str, root: Path) -> list[str]:
    rel = _rel_posix(doc, root)
    if _is_historical(rel):
        return []
    errors: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, pattern in _BANNED_PATTERNS:
            if pattern.search(line):
                errors.append(
                    f"{rel}:{lineno}: banned live-doc pattern ({label}): {line.strip()[:120]}"
                )
    return errors


def _looks_like_local_path(token: str) -> bool:
    token = token.strip()
    if not token or token.startswith(("-", "http://", "https://", "mailto:", "conversation://")):
        return False
    if any(ch in token for ch in ("*", "?", "<", ">", "{", "}", "$", " ", "|", "=")):
        return False
    if token.startswith(("/", "dataforge.", "reporting_engine.", "warehouse://")):
        return False
    # Strip trailing anchor or line reference like file.md#section or file.py:12
    base = token.split("#", 1)[0]
    if ":" in base:
        base = base.split(":", 1)[0]
    if not base or base in _PATH_EXTS:
        return False
    return "/" in base or base.endswith(_PATH_EXTS)


def _check_entry_doc_paths(root: Path) -> list[str]:
    errors: list[str] = []
    for name in _ENTRY_DOCS:
        doc = root / name
        if not doc.is_file():
            continue
        text = doc.read_text(encoding="utf-8", errors="replace")
        for lineno, line in _iter_non_fenced_lines(text):
            for match in _INLINE_CODE_RE.finditer(line):
                token = match.group(1).strip()
                if not _looks_like_local_path(token):
                    continue
                base = token.split("#", 1)[0].split(":", 1)[0].rstrip(".,;")
                if base in OPTIONAL_LOCAL_PATHS:
                    continue
                if not (root / base).exists() and not (doc.parent / base).exists():
                    errors.append(
                        f"{name}:{lineno}: referenced local path does not exist -> `{token}`"
                    )
    return errors


def _check_specs_metadata(root: Path) -> list[str]:
    warnings: list[str] = []
    specs_dir = root / "specs"
    if not specs_dir.is_dir():
        return warnings
    for spec in sorted(specs_dir.glob("*.md")):
        text = spec.read_text(encoding="utf-8", errors="replace")
        head = "\n".join(text.splitlines()[:40])
        missing: list[str] = []
        if not re.search(r"(?im)\bowner\s*:", head):
            missing.append("Owner:")
        if not re.search(r"(?im)\bstatus\s*:", head):
            missing.append("Status:")
        if missing:
            warnings.append(f"{_rel_posix(spec, root)}: missing metadata {', '.join(missing)}")
    return warnings


def run_check(root: Path) -> tuple[list[str], list[str], int]:
    docs = _collect_docs(root)
    anchor_cache: dict[Path, set[str]] = {}
    errors: list[str] = []
    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        anchor_cache[doc.resolve()] = _extract_anchors(text)
        errors.extend(_check_links(doc, text, root, anchor_cache))
        errors.extend(_check_banned_patterns(doc, text, root))
    errors.extend(_check_entry_doc_paths(root))
    warnings = _check_specs_metadata(root)
    return errors, warnings, len(docs)


def _self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "docs").mkdir()
        (root / "specs").mkdir()
        (root / "DECISIONS.md").write_text(
            "Historical path C:\\Users\\alice\\repo and Praneshrajan137 are allowed here.\n",
            encoding="utf-8",
        )
        (root / "README.md").write_text(
            "# Title\n\n"
            "## Valid Section\n\n"
            "Good [link](docs/guide.md#real-heading) and [self](#valid-section).\n"
            "Bad [file](docs/missing.md) and [anchor](docs/guide.md#nope).\n"
            "```markdown\n[ignored](docs/codeblock-missing.md)\n```\n"
            "Bad path C:\\Users\\bob\\x\n"
            "Bad uri file:///c:/tmp/x\n"
            "Bad snow snow://workspace/USER$/db\n"
            "Bad handle Praneshrajan137/dataforge\n"
            "Bad schema https://dataforge.dev/schemas/RepairAttestation/v1.json\n"
            'Bad install pip install -e "../data_quality_env"\n',
            encoding="utf-8",
        )
        (root / "docs" / "guide.md").write_text("# Real Heading\n", encoding="utf-8")
        (root / "specs" / "SPEC_sample.md").write_text("# Sample Spec\n", encoding="utf-8")
        (root / "AGENTS.md").write_text(
            "Optional `DATAFORGE.local.md`, extension `.py`, missing `docs/does_not_exist.md`, valid `docs/guide.md`.\n",
            encoding="utf-8",
        )

        errors, warnings, _count = run_check(root)
        joined = "\n".join(errors)
        expected_substrings = [
            "docs/missing.md",
            "docs/guide.md#nope",
            "local Windows user path",
            "local file URI",
            "Snowflake personal workspace URI",
            "deprecated GitHub handle",
            "removed schema domain URL",
            "dead data_quality_env install",
            "docs/does_not_exist.md",
        ]
        missing = [s for s in expected_substrings if s not in joined]
        unexpected = [
            s
            for s in (
                "codeblock-missing.md",
                "DATAFORGE.local.md",
                "-> `.py`",
                "DECISIONS.md",
                "docs/guide.md#real-heading",
            )
            if s in joined
        ]
        if missing or unexpected or not warnings:
            print(
                f"doc_hygiene self-test FAILED: missing={missing}, unexpected={unexpected}, warnings={warnings}",
                file=sys.stderr,
            )
            return 1
        print(
            f"doc_hygiene self-test passed ({len(errors)} expected error(s) caught, "
            f"{len(warnings)} metadata warning(s) reported)."
        )
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Check live documentation hygiene.")
    mode.add_argument(
        "--self-test", action="store_true", help="Run built-in synthetic break tests."
    )
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT, help="Repository root.")
    args = parser.parse_args(argv)

    if args.self_test:
        return _self_test()

    errors, warnings, count = run_check(args.root.resolve())
    for warning in warnings:
        print(f"WARN: {warning}")
    if errors:
        print(
            f"Doc hygiene check FAILED ({len(errors)} error(s) across {count} file(s)):",
            file=sys.stderr,
        )
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(
        f"Doc hygiene check passed ({count} file(s) checked, {len(warnings)} spec metadata warning(s))."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
