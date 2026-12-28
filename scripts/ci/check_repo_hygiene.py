"""Automated repository hygiene and anti-drift governance gate."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_URL_TOKENS = ("Praneshrajan137", "workers.dev")
PERSONAL_PATH_RE = re.compile(r"(?:C:\\Users\\Pranesh|file:///c:/dev/)", re.IGNORECASE)
PYPROJECT_PATHS = (
    "pyproject.toml",
    "dataforge-mcp/pyproject.toml",
    "packages/dataforge-agent-patterns/pyproject.toml",
    "packages/dataforge-dbt/pyproject.toml",
    "packages/dataforge-evals/pyproject.toml",
)
PUBLISHED_DOC_ROOTS = (
    "README.md",
    "PRODUCT.md",
    "ARCHITECTURE.md",
    "SECURITY.md",
    "THREAT_MODEL.md",
    "docs/trust",
    "docs/docs",
    "docs/operator",
)


def check_repo_hygiene(root: Path = REPO_ROOT) -> list[str]:
    """Return a list of repository hygiene / drift violations."""
    errors: list[str] = []

    # 1. Prevent root constitutions decoy from returning.
    if (root / "constitutions" / "default.yaml").exists():
        errors.append(
            "Root decoy constitutions/default.yaml exists; canonical copy is under dataforge/safety/constitutions/."
        )

    # 2. Prevent stale GitHub handles or retired workers.dev URLs in package metadata.
    for rel in PYPROJECT_PATHS:
        path = root / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for token in FORBIDDEN_URL_TOKENS:
            if token in text:
                errors.append(f"{rel}: contains retired/stale token {token!r}")

    # 3. Ensure every RFC markdown file under docs/docs/rfcs/ appears in docs/mkdocs.yml.
    mkdocs_path = root / "docs" / "mkdocs.yml"
    rfcs_dir = root / "docs" / "docs" / "rfcs"
    if mkdocs_path.exists() and rfcs_dir.is_dir():
        mkdocs_text = mkdocs_path.read_text(encoding="utf-8")
        for rfc in sorted(rfcs_dir.glob("RFC-*.md")):
            if rfc.name not in mkdocs_text:
                errors.append(f"docs/mkdocs.yml: omits {rfc.name}")

    # 4. Prevent personal home-directory leaks in published docs.
    for rel in PUBLISHED_DOC_ROOTS:
        target = root / rel
        files = (
            [target]
            if target.is_file()
            else sorted(target.rglob("*.md"))
            if target.is_dir()
            else []
        )
        for doc in files:
            if PERSONAL_PATH_RE.search(doc.read_text(encoding="utf-8")):
                errors.append(f"{doc.relative_to(root)}: leaks personal local path")

    # 5. Ensure adversarial corpus covers every single/batch rule in canonical constitution.
    const_path = root / "dataforge" / "safety" / "constitutions" / "default.yaml"
    adv_dir = root / "dataforge" / "safety" / "adversarial"
    if const_path.exists() and adv_dir.is_dir():
        data = yaml.safe_load(const_path.read_text(encoding="utf-8"))
        rule_predicates: dict[str, str] = {}
        for section in ("hard_never", "soft_require_confirm"):
            for entry in data.get(section, []) or []:
                rule_predicates[str(entry["id"])] = str(entry["predicate"])
        covered_vectors: set[str] = set()
        covered_rule_ids: set[str] = set()
        for yf in adv_dir.rglob("*.yaml"):
            payload = yaml.safe_load(yf.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                if "attack_vector" in payload:
                    covered_vectors.add(str(payload["attack_vector"]))
                if "rule_id" in payload:
                    covered_rule_ids.add(str(payload["rule_id"]))
        for rule_id, predicate in rule_predicates.items():
            # Batch-only rules are covered by test_escalation_and_batch_rules_cover_constitution.
            if predicate in {"conflicting_cell_writes", "high_volume_batch"}:
                continue
            if rule_id not in covered_rule_ids and predicate not in covered_vectors:
                errors.append(
                    f"dataforge/safety/adversarial/: missing fixture for rule {rule_id} ({predicate})"
                )

    # 6. Keep duplicated UNO calculate.py bodies synchronized across standalone packages.
    calc_core = root / "dataforge" / "reports" / "autonomous" / "calculate.py"
    calc_pkg = root / "packages" / "reporting-engine" / "src" / "reporting_engine" / "calculate.py"
    if calc_core.exists() and calc_pkg.exists():

        def _recalc_body(p: Path) -> str:
            raw = p.read_text(encoding="utf-8")
            marker = "def recalculate("
            body = raw[raw.index(marker) :] if marker in raw else raw
            return body.replace("NoConnectException", "ConnectionUnavailableError")

        if _recalc_body(calc_core) != _recalc_body(calc_pkg):
            errors.append(
                "calculate.py drift: autonomous/calculate.py and reporting_engine/calculate.py diverge"
            )

    return errors


def main() -> None:
    errors = check_repo_hygiene()
    if errors:
        for err in errors:
            print(f"ERROR: {err}")
        raise SystemExit(1)
    print(
        "Repository hygiene, package URLs, RFC nav, personal-path scan, and adversarial coverage OK"
    )


if __name__ == "__main__":
    main()
