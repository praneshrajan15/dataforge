"""Read-only commit attribution and per-cell diff for heuristic benchmark anchor drift.

Runs each candidate git revision in an isolated temporary worktree using a fresh Python
subprocess so imports strictly resolve to that revision (never HEAD). Designed to execute
offline on a hosted GitHub Actions runner after datasets are pre-fetched and hash-verified.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FROZEN_ARTIFACT = PROJECT_ROOT / "eval" / "results" / "agent_comparison.json"
DEFAULT_BISECT_BASE = "6280b643b9b47ff735c2476b534dd6bc979044ff"
DEFAULT_BASELINE_REF = "ac7fd5c^"
WATCHED_PATHS = (
    "dataforge/bench",
    "dataforge/detectors",
    "dataforge/repairers",
    "dataforge/verifier",
    "dataforge/safety",
)

# Executed inside each detached worktree so imports resolve strictly to that commit.
_PROBE_SCRIPT = r"""
import json
import os
import sys
from pathlib import Path

worktree = Path(os.getcwd()).resolve()
sys.path = [str(worktree)] + [
    entry
    for entry in sys.path
    if entry and Path(entry).resolve() != Path(os.environ["DATAFORGE_MAIN_REPO"]).resolve()
]

import dataforge
from dataforge.bench.core import score_repairs
from dataforge.bench.error_classes import score_repairs_by_class
from dataforge.bench.methods import _repairs_from_proposed_fixes
from dataforge.datasets.real_world import load_real_world_dataset

resolved_pkg = Path(dataforge.__file__).resolve()
if not resolved_pkg.is_relative_to(worktree):
    raise SystemExit(
        f"Import isolation failed: loaded dataforge from {resolved_pkg}, expected under {worktree}"
    )

datasets = json.loads(os.environ["DATAFORGE_PROBE_DATASETS"])
out = {"module_file": str(resolved_pkg), "datasets": {}}
for name in datasets:
    loaded = load_real_world_dataset(
        name,
        verify_hashes=True,
        allow_embedded_fallback=False,
    )
    raw = _repairs_from_proposed_fixes(loaded)
    if isinstance(raw, tuple):
        repairs, detected_cells = raw
    else:
        repairs, detected_cells = raw, set()
    metrics = score_repairs(loaded.ground_truth, repairs)
    by_class = {}
    if isinstance(raw, tuple):
        for cls_name, cls_score in score_repairs_by_class(
            loaded.ground_truth, repairs, detected_cells
        ).items():
            by_class[cls_name] = cls_score.model_dump(mode="json")
    gt_map = {(c.row, c.column): (c.dirty_value, c.clean_value) for c in loaded.ground_truth}
    predictions = []
    for repair in sorted(repairs, key=lambda item: (item.row, item.column, item.new_value)):
        key = (repair.row, repair.column)
        dirty_value = str(loaded.dirty_df.at[repair.row, repair.column])
        clean_value = str(loaded.clean_df.at[repair.row, repair.column])
        if key in gt_map:
            outcome = "tp" if repair.new_value == gt_map[key][1] else "fp_wrong_value"
        else:
            outcome = "fp_clean_cell"
        predictions.append(
            {
                "row": repair.row,
                "column": repair.column,
                "dirty_value": dirty_value,
                "clean_value": clean_value,
                "new_value": repair.new_value,
                "reason": repair.reason,
                "outcome": outcome,
            }
        )
    out["datasets"][name] = {
        "tp": metrics.tp,
        "fp": metrics.fp,
        "fn": metrics.fn,
        "f1": round(metrics.f1, 4),
        "precision": round(metrics.precision, 4),
        "recall": round(metrics.recall, 4),
        "prediction_count": len(repairs),
        "detected_count": len(detected_cells),
        "by_class": by_class,
        "predictions": predictions,
    }

print(json.dumps(out))
"""


def _git(*args: str, cwd: Path = PROJECT_ROOT) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def _resolve_sha(ref: str) -> str:
    return _git("rev-parse", "--verify", f"{ref}^{{commit}}")


def _commit_summary(sha: str) -> dict[str, str]:
    subject = _git("show", "-s", "--format=%s", sha)
    date = _git("show", "-s", "--format=%cI", sha)
    return {"sha": sha, "short": sha[:7], "date": date, "subject": subject}


def _frozen_expectations(artifact: Path, datasets: list[str]) -> dict[str, dict[str, Any]]:
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    found: dict[str, dict[str, Any]] = {}
    for record in payload.get("records", []):
        dataset = record.get("dataset")
        if record.get("method") == "heuristic" and dataset in datasets and dataset not in found:
            found[dataset] = {
                "tp": int(record["tp"]),
                "fp": int(record["fp"]),
                "fn": int(record["fn"]),
                "f1": round(float(record["f1"]), 4),
            }
    return found


def _counts(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "tp": entry["tp"],
        "fp": entry["fp"],
        "fn": entry["fn"],
        "f1": entry["f1"],
        "prediction_count": entry["prediction_count"],
        "detected_count": entry["detected_count"],
    }


def _probe_revision(
    sha: str,
    datasets: list[str],
    *,
    timeout_s: int,
    tmp_root: Path,
) -> dict[str, Any]:
    wt_dir = tmp_root / f"wt-{sha[:12]}"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(wt_dir), sha],
        cwd=PROJECT_ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        env = {
            "HOME": os.environ.get("HOME", ""),
            "PATH": os.environ.get("PATH", ""),
            "LANG": "C.UTF-8",
            "OPENBLAS_NUM_THREADS": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "DATAFORGE_MAIN_REPO": str(PROJECT_ROOT),
            "DATAFORGE_PROBE_DATASETS": json.dumps(datasets),
        }
        proc = subprocess.run(
            [sys.executable, "-c", _PROBE_SCRIPT],
            cwd=wt_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Probe failed at {sha[:7]} (rc={proc.returncode}): {proc.stderr.strip()[-1500:]}"
            )
        loaded = json.loads(proc.stdout)
        if not isinstance(loaded, dict):
            raise RuntimeError(f"Probe returned non-object JSON at {sha[:7]}")
        return loaded
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_dir)],
            cwd=PROJECT_ROOT,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _cell_diff(
    baseline_preds: list[dict[str, Any]],
    head_preds: list[dict[str, Any]],
) -> dict[str, Any]:
    base_map = {(p["row"], p["column"]): p for p in baseline_preds}
    head_map = {(p["row"], p["column"]): p for p in head_preds}
    removed = []
    changed = []
    added = []
    for key in sorted(base_map):
        if key not in head_map:
            removed.append(base_map[key])
        elif (
            base_map[key]["new_value"] != head_map[key]["new_value"]
            or base_map[key]["outcome"] != head_map[key]["outcome"]
        ):
            changed.append({"baseline": base_map[key], "head": head_map[key]})
    for key in sorted(head_map):
        if key not in base_map:
            added.append(head_map[key])
    return {"removed": removed, "changed": changed, "added": added}


def _matches_counts(result: dict[str, Any], target: dict[str, Any]) -> bool:
    return all(result[field] == target[field] for field in ("tp", "fp", "fn", "f1"))


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-ref", default=DEFAULT_BASELINE_REF)
    parser.add_argument("--head-ref", default="HEAD")
    parser.add_argument("--bisect-base", default=DEFAULT_BISECT_BASE)
    parser.add_argument("--bisect-if-needed", action="store_true")
    parser.add_argument("--max-scan-commits", type=int, default=25)
    parser.add_argument("--timeout-s", type=int, default=240)
    parser.add_argument("--datasets", default="hospital,flights")
    parser.add_argument("--frozen-artifact", type=Path, default=FROZEN_ARTIFACT)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    datasets = [item.strip() for item in args.datasets.split(",") if item.strip()]
    if not datasets:
        raise SystemExit("At least one dataset is required.")

    frozen = _frozen_expectations(args.frozen_artifact, datasets)
    head_sha = _resolve_sha(args.head_ref)
    baseline_sha = _resolve_sha(args.baseline_ref)
    lead_sha = _resolve_sha("ac7fd5c")

    key_shas: list[str] = []
    for sha in (baseline_sha, lead_sha, head_sha):
        if sha not in key_shas:
            key_shas.append(sha)

    measurements: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}

    with tempfile.TemporaryDirectory(prefix="dataforge-anchor-attrib-") as raw_tmp:
        tmp_root = Path(raw_tmp)
        for sha in key_shas:
            print(f"[attribute] probing {sha[:7]} ...", flush=True)
            measurements[sha] = _probe_revision(
                sha, datasets, timeout_s=args.timeout_s, tmp_root=tmp_root
            )

        baseline_matches_frozen = all(
            _matches_counts(measurements[baseline_sha]["datasets"][ds], frozen[ds])
            for ds in datasets
            if ds in frozen
        )
        baseline_equals_head = all(
            _matches_counts(
                measurements[baseline_sha]["datasets"][ds],
                measurements[head_sha]["datasets"][ds],
            )
            for ds in datasets
        )

        scan_order: list[str] = []
        if args.bisect_if_needed and (not baseline_matches_frozen or baseline_equals_head):
            bisect_base_sha = _resolve_sha(args.bisect_base)
            raw_log = _git(
                "rev-list",
                "--first-parent",
                "--reverse",
                f"{bisect_base_sha}..{head_sha}",
                "--",
                *WATCHED_PATHS,
            )
            candidates = [bisect_base_sha, *[line for line in raw_log.splitlines() if line]]
            if len(candidates) > args.max_scan_commits:
                candidates = candidates[-args.max_scan_commits :]
            for sha in candidates:
                if sha not in scan_order:
                    scan_order.append(sha)
                if sha in measurements or sha in errors:
                    continue
                print(f"[attribute] scanning {sha[:7]} ...", flush=True)
                try:
                    measurements[sha] = _probe_revision(
                        sha, datasets, timeout_s=args.timeout_s, tmp_root=tmp_root
                    )
                except Exception as exc:  # noqa: BLE001
                    errors[sha] = str(exc)

    timeline = []
    transitions = []
    ordered_shas = [sha for sha in (scan_order or key_shas) if sha in measurements]
    if head_sha not in ordered_shas and head_sha in measurements:
        ordered_shas.append(head_sha)
    previous_sha: str | None = None
    for sha in ordered_shas:
        summary = _commit_summary(sha)
        per_ds = {ds: _counts(measurements[sha]["datasets"][ds]) for ds in datasets}
        timeline.append({**summary, "datasets": per_ds})
        if previous_sha is not None:
            moved = {}
            for ds in datasets:
                prev_ds = measurements[previous_sha]["datasets"][ds]
                curr_ds = measurements[sha]["datasets"][ds]
                if not _matches_counts(prev_ds, curr_ds):
                    moved[ds] = {
                        "before": _counts(prev_ds),
                        "after": _counts(curr_ds),
                        "tp_fn_unchanged": prev_ds["tp"] == curr_ds["tp"]
                        and prev_ds["fn"] == curr_ds["fn"],
                        "cell_diff": _cell_diff(prev_ds["predictions"], curr_ds["predictions"]),
                    }
            if moved:
                transitions.append(
                    {
                        "from": _commit_summary(previous_sha),
                        "to": summary,
                        "moved": moved,
                    }
                )
        previous_sha = sha

    baseline_vs_head = {}
    for ds in datasets:
        base_ds = measurements[baseline_sha]["datasets"][ds]
        head_ds = measurements[head_sha]["datasets"][ds]
        baseline_vs_head[ds] = {
            "baseline": _counts(base_ds),
            "head": _counts(head_ds),
            "tp_fn_unchanged": base_ds["tp"] == head_ds["tp"] and base_ds["fn"] == head_ds["fn"],
            "by_class_baseline": base_ds["by_class"],
            "by_class_head": head_ds["by_class"],
            "cell_diff": _cell_diff(base_ds["predictions"], head_ds["predictions"]),
        }

    report = {
        "schema_version": "dataforge_anchor_drift_attribution_v1",
        "frozen_artifact": str(args.frozen_artifact.relative_to(PROJECT_ROOT)),
        "frozen_expectations": frozen,
        "baseline_ref": args.baseline_ref,
        "baseline_commit": _commit_summary(baseline_sha),
        "head_commit": _commit_summary(head_sha),
        "baseline_matches_frozen": baseline_matches_frozen,
        "baseline_equals_head": baseline_equals_head,
        "timeline": timeline,
        "transitions": transitions,
        "baseline_vs_head": baseline_vs_head,
        "probe_errors": errors,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote attribution report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
