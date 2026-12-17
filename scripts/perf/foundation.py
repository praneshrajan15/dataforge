"""Compare the historical optimization bundle with the candidate on the same CSV.

Only the host runs this probe. The isolated interpreters share inputs, dependencies and
working paths. Timing excludes receipt capture, attribute tracing and recovery.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import sys
from pathlib import Path
from time import perf_counter
from typing import Any
from unittest.mock import patch


def _run(request: Any, *, trace: bool) -> tuple[Any, dict[str, Any]]:
    from dataforge import run_repair_pipeline
    from dataforge.repairers.fd_violation import FDViolationRepairer
    from dataforge.verifier.smt import SMTVerifier

    propose = FDViolationRepairer.propose
    verify = SMTVerifier.verify
    stats: dict[str, Any] = {
        "fd": [],
        "smt": [],
        "fd_calls": 0,
        "smt_calls": 0,
        "fd_ms": 0.0,
        "smt_ms": 0.0,
    }

    def record_proposal(self: Any, issue: Any, *args: Any, **kwargs: Any) -> Any:
        started = perf_counter()
        result = propose(self, issue, *args, **kwargs)
        stats["fd_ms"] += (perf_counter() - started) * 1000
        stats["fd_calls"] += 1
        if trace:
            retry = kwargs.get("retry_context")
            stats["fd"].append(
                {
                    "issue": issue.model_dump(mode="json"),
                    "rejected_values": sorted(retry.rejected_values) if retry is not None else [],
                    "proposal": result.model_dump(mode="json") if result is not None else None,
                }
            )
        return result

    def record_verification(self: Any, df: Any, fixes: Any, *args: Any, **kwargs: Any) -> Any:
        started = perf_counter()
        result = verify(self, df, fixes, *args, **kwargs)
        stats["smt_ms"] += (perf_counter() - started) * 1000
        stats["smt_calls"] += 1
        if trace:
            stats["smt"].append(
                {
                    "proposals": [fix.model_dump(mode="json") for fix in fixes],
                    "result": result.model_dump(mode="json"),
                }
            )
        return result

    with (
        patch.object(FDViolationRepairer, "propose", record_proposal),
        patch.object(SMTVerifier, "verify", record_verification),
    ):
        started = perf_counter()
        result = run_repair_pipeline(request)
        stats["wall_ms"] = (perf_counter() - started) * 1000
    return result, stats


def measure(project: Path, root: Path) -> dict:
    sys.path.insert(0, str(project.resolve()))
    import dataforge
    from dataforge import RepairPipelineRequest, Schema, revert_transaction, run_repair_pipeline
    from dataforge.verifier.schema import FunctionalDependency

    assert Path(dataforge.__file__).resolve().is_relative_to(project.resolve())
    path = root.resolve() / "premise.csv"
    records = ["id,region,city"]
    for group in range(32):
        for offset in range(8):
            city = "unexpected" if offset == 7 and group % 4 == 0 else f"city{group}"
            records.append(f"{group * 8 + offset},area{group},{city}")
    initial = ("\n".join(records) + "\n").encode()
    path.write_bytes(initial)
    schema = Schema(functional_dependencies=(FunctionalDependency(("region",), "city"),))
    request = RepairPipelineRequest(source_path=path, schema=schema)
    observed, stats = _run(request, trace=True)
    assert stats["fd_calls"] and stats["smt_calls"] and observed.fixes
    samples = []
    for _ in range(5):
        start = perf_counter()
        result = run_repair_pipeline(request)
        samples.append(round((perf_counter() - start) * 1000, 3))
        assert result.model_dump(mode="json") == observed.model_dump(mode="json")
        assert path.read_bytes() == initial
    trace = {name: stats[name] for name in ("fd", "smt")}

    def digest(value: object) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

    applied = run_repair_pipeline(request.model_copy(update={"mode": "apply"}))
    assert applied.receipt.applied and applied.receipt.txn_id
    after = path.read_bytes()
    assert after != initial and b"unexpected" not in after
    revert_transaction(applied.receipt.txn_id, search_root=root)
    assert path.read_bytes() == initial
    return {
        "receipt": digest(observed.model_dump(mode="json")),
        "trace": digest(trace),
        "input_sha": hashlib.sha256(initial).hexdigest(),
        "output_sha": hashlib.sha256(after).hexdigest(),
        "recovered": True,
        "samples_ms": samples,
        "median_ms": statistics.median(samples),
    }


if __name__ == "__main__":
    if sys.argv[1] == "compare":
        rows = [json.loads(Path(p).read_bytes()) for p in sys.argv[2:]]
        assert len(rows) >= 3
        for k in ("receipt", "trace", "input_sha", "output_sha", "recovered"):
            if len({r[k] for r in rows}) != 1:
                raise SystemExit(f"Do not promote the optimization bundle: {k} differs")
        print("Equivalent dry-run receipts, traces and restored bytes on this fixture only")
    else:
        data = measure(Path(sys.argv[1]), Path.cwd())
        print(json.dumps(data))
        Path(sys.argv[2]).write_text(json.dumps(data), encoding="utf-8")
