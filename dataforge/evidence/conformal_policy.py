"""Distribution-free budgeted evidence acquisition and drift gating.

Wraps :mod:`dataforge.conformal` to govern when an uncertain row triggers a
budgeted supplemental lookup versus a safe abstention (hold). No counterfactual
outcomes are fabricated for unasked pages.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from dataforge.conformal import (
    ABSTAIN_THRESHOLD,
    LabeledSample,
    certify_threshold,
    min_samples_for_certification,
    population_stability_index,
)

DEFAULT_CONFORMAL_GRID: tuple[float, ...] = (0.5, 0.75, 0.9, 0.95, 1.0)


class PageCandidate(BaseModel):
    """A bounded, costed supplemental evidence page eligible for acquisition."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    page_id: str = Field(min_length=1, max_length=128)
    cost: int = Field(ge=1, le=128)
    firm: bool = True
    estimated_resolutions: int = Field(default=1, ge=0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class PageOutcome(BaseModel):
    """An observed outcome from a previously acquired page (never imputed)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    page_id: str = Field(min_length=1, max_length=128)
    confidence: float = Field(ge=0.0, le=1.0)
    resolved: bool
    cost: int = Field(ge=1, le=128)
    contradicts_prior: bool = False


class ConformalAcquisitionDecision(BaseModel):
    """Auditable stop/acquire/abstain verdict for one acquisition step."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    action: Literal["acquire", "abstain"]
    selected_page_id: str | None = None
    score: float = 0.0
    threshold: float = ABSTAIN_THRESHOLD
    certified: bool = False
    psi: float = 0.0
    drift_frozen: bool = False
    calibration_count: int = 0
    min_required_samples: int = 0
    reason: str


def _empirical_yield_rate(page_id: str, history: Sequence[PageOutcome]) -> float:
    """Laplace-smoothed resolution rate for one observed page ID."""
    matching = [obs for obs in history if obs.page_id == page_id]
    if not matching:
        return 0.5
    successes = sum(1 for obs in matching if obs.resolved and not obs.contradicts_prior)
    return (0.5 + successes) / (1.0 + len(matching))


def select_next_page(
    candidates: Sequence[PageCandidate],
    *,
    remaining_budget: int,
    history: Sequence[PageOutcome] = (),
    reference_scores: Sequence[float] = (),
    live_scores: Sequence[float] = (),
    alpha: float = 0.05,
    delta: float = 0.05,
    min_support: int = 30,
    psi_limit: float = 0.25,
    contradiction_seen: bool = False,
) -> ConformalAcquisitionDecision:
    """Choose the best affordable supplemental page or safely abstain.

    Guarantees:
    - Never selects a page whose ``cost > remaining_budget``.
    - Freezes optimistic heuristic routing whenever ``contradiction_seen`` is
      true or ``population_stability_index(reference_scores, live_scores) > psi_limit``.
      While frozen, only ``firm`` pages with positive estimated yield may still
      be acquired; speculative soft pages are held.
    - Reports exact conformal threshold certification from ``history`` over the
      label-independent :data:`DEFAULT_CONFORMAL_GRID`.
    """
    if remaining_budget <= 0:
        return ConformalAcquisitionDecision(
            action="abstain",
            reason="budget_exhausted",
        )
    affordable = [page for page in candidates if page.cost <= remaining_budget]
    if not affordable:
        return ConformalAcquisitionDecision(
            action="abstain",
            reason="no_affordable_page",
        )

    psi = (
        population_stability_index(reference_scores, live_scores)
        if reference_scores and live_scores
        else 0.0
    )
    drift_frozen = (
        contradiction_seen or psi > psi_limit or any(obs.contradicts_prior for obs in history)
    )

    calibration: list[LabeledSample] = [
        (obs.confidence, obs.resolved and not obs.contradicts_prior) for obs in history
    ]
    certified_threshold = (
        certify_threshold(
            calibration,
            alpha=alpha,
            delta=delta,
            min_support=min_support,
            grid=DEFAULT_CONFORMAL_GRID,
            prune_infeasible=True,
        )
        if calibration
        else None
    )
    threshold = ABSTAIN_THRESHOLD if certified_threshold is None else certified_threshold
    min_needed = min_samples_for_certification(alpha, delta)

    eligible = [
        page
        for page in affordable
        if page.estimated_resolutions > 0 and (not drift_frozen or page.firm)
    ]
    if not eligible:
        reason = "drift_frozen" if drift_frozen else "no_positive_yield"
        return ConformalAcquisitionDecision(
            action="abstain",
            threshold=threshold,
            certified=certified_threshold is not None,
            psi=psi,
            drift_frozen=drift_frozen,
            calibration_count=len(calibration),
            min_required_samples=min_needed,
            reason=reason,
        )

    def rank(page: PageCandidate) -> tuple[float, int, str]:
        if certified_threshold is not None and not drift_frozen:
            rate = _empirical_yield_rate(page.page_id, history)
        elif page.firm:
            # Conservative prior for firm authoritative pages when uncertified/frozen.
            rate = 0.75 if page.confidence >= 0.5 else 0.5
        else:
            rate = min(0.5, _empirical_yield_rate(page.page_id, history))
        score = (page.estimated_resolutions * rate) / page.cost
        return (round(score, 6), 1 if page.firm else 0, page.page_id)

    best = max(eligible, key=rank)
    best_score, _, _ = rank(best)
    return ConformalAcquisitionDecision(
        action="acquire",
        selected_page_id=best.page_id,
        score=best_score,
        threshold=threshold,
        certified=certified_threshold is not None,
        psi=psi,
        drift_frozen=drift_frozen,
        calibration_count=len(calibration),
        min_required_samples=min_needed,
        reason="drift_frozen_firm_only" if drift_frozen else "selected_by_yield_per_cost",
    )
