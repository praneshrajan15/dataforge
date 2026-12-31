"""Stress-test Phase 2 conformal drift-freeze under budget constraints.

Compares two acquisition policies over 20 unseen seeds × 10 consecutive closes
where a cheap soft vendor feed (cost=1, firm=False) degrades after a PSI drift
shift at close #4 and occasionally introduces a contradiction, while a firm
authoritative partition (cost=2, firm=True) stays accurate under budget=2:

1. ``naive_greedy_yield_per_cost`` — ranks solely by estimated_resolutions/cost
   with no PSI drift freeze and no contradiction freeze.
2. ``conformal_drift_frozen`` — ``dataforge.evidence.conformal_policy.select_next_page``
   freezing speculative soft pages when PSI exceeds ``0.25`` or a contradiction
   is observed, spending the budget on the firm authoritative partition.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any

from dataforge.evidence.conformal_policy import PageCandidate, PageOutcome, select_next_page


def _naive_select(candidates: list[PageCandidate], *, remaining_budget: int) -> str | None:
    affordable = [
        p for p in candidates if p.cost <= remaining_budget and p.estimated_resolutions > 0
    ]
    if not affordable:
        return None
    best = max(affordable, key=lambda p: (p.estimated_resolutions / p.cost, p.page_id))
    return best.page_id


def run_ablation(*, num_seeds: int = 20, closes_per_seed: int = 10) -> dict[str, Any]:
    """Compare naive greedy vs. conformal drift-frozen acquisition on unseen seeds."""
    naive_resolved = 0
    naive_contradictions = 0
    naive_budget = 0

    conformal_resolved = 0
    conformal_contradictions = 0
    conformal_budget = 0
    drift_freeze_triggers = 0

    for seed in range(100, 100 + num_seeds):
        rng = random.Random(seed)
        # Reference window drawn from the healthy pre-drift distribution (same as calibration).
        reference_scores = [round(rng.uniform(0.85, 0.98), 3) for _ in range(40)]
        conformal_history: list[PageOutcome] = []
        contradiction_seen = False

        for close_idx in range(closes_per_seed):
            drifted = close_idx >= 3
            # Live score distribution shifts sharply after close #3 (PSI >> 0.25).
            live_scores = (
                [round(rng.uniform(0.05, 0.25), 3) for _ in range(40)]
                if drifted
                else [round(rng.uniform(0.85, 0.98), 3) for _ in range(40)]
            )
            candidates = [
                PageCandidate(
                    page_id="soft-vendor-feed",
                    cost=1,
                    firm=False,
                    estimated_resolutions=4,
                    confidence=0.85 if not drifted else 0.2,
                ),
                PageCandidate(
                    page_id="firm-issuer-partition",
                    cost=2,
                    firm=True,
                    estimated_resolutions=4,
                    confidence=0.95,
                ),
            ]
            # Ground-truth outcomes for this close:
            # - Before drift, soft feed resolves 3 rows cleanly (cheaper).
            # - After drift, soft feed resolves 0 rows and contradicts prior 40% of the time;
            #   firm partition always resolves 4 rows cleanly.
            soft_yield = 3 if not drifted else 0
            soft_contradicts = drifted and rng.random() < 0.4
            firm_yield = 4

            # Arm 1: Naive greedy picks soft (4/1=4.0 > 4/2=2.0), leaving budget=1 (cannot buy firm).
            pick_naive = _naive_select(candidates, remaining_budget=2)
            if pick_naive == "soft-vendor-feed":
                naive_budget += 1
                naive_resolved += soft_yield
                if soft_contradicts:
                    naive_contradictions += 1
            elif pick_naive == "firm-issuer-partition":
                naive_budget += 2
                naive_resolved += firm_yield

            # Arm 2: Conformal drift-frozen policy.
            decision = select_next_page(
                candidates,
                remaining_budget=2,
                history=conformal_history,
                reference_scores=reference_scores,
                live_scores=live_scores,
                psi_limit=0.25,
                contradiction_seen=contradiction_seen,
            )
            if decision.drift_frozen:
                drift_freeze_triggers += 1
            if decision.selected_page_id == "soft-vendor-feed":
                conformal_budget += 1
                conformal_resolved += soft_yield
                if soft_contradicts:
                    conformal_contradictions += 1
                    contradiction_seen = True
                conformal_history.append(
                    PageOutcome(
                        page_id="soft-vendor-feed",
                        confidence=candidates[0].confidence,
                        resolved=soft_yield > 0,
                        cost=1,
                        contradicts_prior=soft_contradicts,
                    )
                )
            elif decision.selected_page_id == "firm-issuer-partition":
                conformal_budget += 2
                conformal_resolved += firm_yield
                conformal_history.append(
                    PageOutcome(
                        page_id="firm-issuer-partition",
                        confidence=candidates[1].confidence,
                        resolved=True,
                        cost=2,
                        contradicts_prior=False,
                    )
                )

    expected_drifted = num_seeds * (closes_per_seed - 3)
    healthy_closes = num_seeds * 3
    gates = {
        "conformal_beats_naive_resolutions": conformal_resolved > naive_resolved,
        "conformal_fewer_contradictions_under_drift": (
            conformal_contradictions <= naive_contradictions and conformal_contradictions == 0
        ),
        "drift_freeze_covered_drifted_with_low_false_alarm": (
            expected_drifted
            <= drift_freeze_triggers
            <= expected_drifted + max(1, healthy_closes // 10)
        ),
    }
    return {
        "schema": 1,
        "scope": "synthetic_conformal_drift_ablation_only",
        "config": {"num_seeds": num_seeds, "closes_per_seed": closes_per_seed, "budget": 2},
        "arms": {
            "naive_greedy_yield_per_cost": {
                "resolved_rows": naive_resolved,
                "contradictions_hit": naive_contradictions,
                "budget_used": naive_budget,
            },
            "conformal_drift_frozen": {
                "resolved_rows": conformal_resolved,
                "contradictions_hit": conformal_contradictions,
                "budget_used": conformal_budget,
                "drift_freeze_triggers": drift_freeze_triggers,
            },
        },
        "gates": gates,
        "all_gates_passed": all(gates.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run conformal drift-freeze ablation.")
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run_ablation(num_seeds=args.seeds)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    if not report["all_gates_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
