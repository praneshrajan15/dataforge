"""Unit tests for distribution-free budgeted evidence acquisition policy."""

from __future__ import annotations

from dataforge.conformal import ABSTAIN_THRESHOLD
from dataforge.evidence.conformal_policy import PageCandidate, PageOutcome, select_next_page


def test_budget_exhausted_and_unaffordable_abstain() -> None:
    page = PageCandidate(page_id="credit-note-1", cost=3, firm=True, estimated_resolutions=2)
    empty = select_next_page([page], remaining_budget=0)
    assert empty.action == "abstain"
    assert empty.reason == "budget_exhausted"

    too_costly = select_next_page([page], remaining_budget=2)
    assert too_costly.action == "abstain"
    assert too_costly.reason == "no_affordable_page"


def test_uncertified_history_abstains_at_sentinel_threshold() -> None:
    page = PageCandidate(page_id="p1", cost=1, firm=True, estimated_resolutions=2)
    decision = select_next_page([page], remaining_budget=1, history=())
    assert decision.action == "acquire"
    assert decision.certified is False
    assert decision.threshold == ABSTAIN_THRESHOLD


def test_drift_freezes_soft_pages_but_allows_firm_authority() -> None:
    soft = PageCandidate(page_id="soft-hint", cost=1, firm=False, estimated_resolutions=5)
    firm = PageCandidate(page_id="issuer-part", cost=2, firm=True, estimated_resolutions=1)

    only_soft = select_next_page(
        [soft],
        remaining_budget=2,
        reference_scores=[0.9] * 40,
        live_scores=[0.1] * 40,
    )
    assert only_soft.action == "abstain"
    assert only_soft.drift_frozen is True
    assert only_soft.reason == "drift_frozen"

    with_firm = select_next_page(
        [soft, firm],
        remaining_budget=2,
        reference_scores=[0.9] * 40,
        live_scores=[0.1] * 40,
    )
    assert with_firm.action == "acquire"
    assert with_firm.selected_page_id == "issuer-part"
    assert with_firm.reason == "drift_frozen_firm_only"


def test_contradiction_triggers_freeze_and_yield_per_cost_ranking() -> None:
    cheap_high = PageCandidate(page_id="cheap", cost=1, firm=True, estimated_resolutions=3)
    expensive_low = PageCandidate(page_id="pricey", cost=4, firm=True, estimated_resolutions=2)
    chosen = select_next_page([expensive_low, cheap_high], remaining_budget=5)
    assert chosen.action == "acquire"
    assert chosen.selected_page_id == "cheap"

    contradicted = select_next_page(
        [PageCandidate(page_id="soft", cost=1, firm=False, estimated_resolutions=3)],
        remaining_budget=3,
        history=[
            PageOutcome(
                page_id="soft",
                confidence=0.95,
                resolved=True,
                cost=1,
                contradicts_prior=True,
            )
        ],
    )
    assert contradicted.action == "abstain"
    assert contradicted.drift_frozen is True
