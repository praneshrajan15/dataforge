"""Replay deterministic repair on synthetic dirty cells and protect the historical record."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

import pandas as pd

from dataforge.bench.methods import _repairs_from_proposed_fixes, run_heuristic_episode
from dataforge.datasets.real_world import RealWorldDataset, _compute_ground_truth
from dataforge.datasets.registry import DatasetMetadata
from dataforge.engine.repair import RepairPipelineRequest, run_repair_pipeline


def main() -> None:
    # A change to the historical claim needs an independently authorized corpus rerun.
    historical = subprocess.check_output(
        ["git", "hash-object", "eval/results/agent_comparison.json"]
    )
    if historical.strip() != b"7a893cd6cc1fecbd353184036b0e637f56ab8db7":
        raise SystemExit(
            "Historical benchmark changed. Review and remeasure under separate authority."
        )
    clean = pd.DataFrame(
        [(str(i), f"site{i % 10}", f"zone{i % 10}") for i in range(500)],
        columns=["id", "site", "zone"],
    )
    dirty = clean.copy()
    dirty.loc[:9, "zone"] = ""
    case = RealWorldDataset(
        metadata=DatasetMetadata(
            name="synthetic",
            domain="sites",
            n_rows=len(clean),
            n_columns=3,
            error_provenance="synthetic",
            tier="diagnostic",
            source_urls=("offline:dirty", "offline:clean"),
            source_revision="sites-1",
            citation="generated in this check",
            dirty_sha256=hashlib.sha256(dirty.to_csv(index=False).encode()).hexdigest(),
            clean_sha256=hashlib.sha256(clean.to_csv(index=False).encode()).hexdigest(),
            tier_reason="regression coverage only",
        ),
        dirty_df=dirty,
        clean_df=clean,
        canonical_columns=tuple(clean.columns),
        ground_truth=_compute_ground_truth(dirty, clean),
        dirty_sha256=hashlib.sha256(dirty.to_csv(index=False).encode()).hexdigest(),
        clean_sha256=hashlib.sha256(clean.to_csv(index=False).encode()).hexdigest(),
    )
    result = run_heuristic_episode(case, seed=42)
    print("Synthetic sites", result)
    proposals, detected = _repairs_from_proposed_fixes(case)
    print("Proposed", proposals)
    assert all((i, "zone") in detected for i in range(10))
    # 0bddfd3 scored 0 TP, 2 FP and 10 FN. Verify coordinates and values
    # separately in the benchmark and in the actual file workflow.
    expected = [(i, "zone", f"zone{i}") for i in range(10)]
    assert (result.tp, result.fp, result.fn, result.llm_calls) == (10, 0, 0, 0)
    assert sorted((p.row, p.column, p.new_value) for p in proposals) == expected
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "sites.csv"
        before = dirty.to_csv(index=False).encode()
        source.write_bytes(before)
        run = run_repair_pipeline(RepairPipelineRequest(source_path=source, mode="apply"))
        held = run.receipt.suggested_fixes
        assert sorted((p.row, p.column, p.new_value) for p in held) == expected
        assert not run.fixes and not run.receipt.applied
        assert source.read_bytes() == before, "a schema-free proposal changed protected values"


if __name__ == "__main__":
    main()
