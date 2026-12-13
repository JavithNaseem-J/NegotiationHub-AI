"""Unit tests for UtilityScorer and preloaded demo scenarios (AC-01, AC-04)."""

import pytest

from app.domain.demos import get_demo_scenario, list_demo_scenarios
from app.domain.guardrails import BuyerRules, StructuredOffer
from app.domain.scoring import (
    ScoringPreset,
    ScoringWeights,
    VendorOfferCandidate,
    rank_compliant_offers,
    resolve_weights,
    score_offer,
)


def _rules() -> BuyerRules:
    return BuyerRules(
        target_unit_price=160.0,
        max_unit_price=180.0,
        max_delivery_days=14,
        allowed_payment_terms=("NET_60", "NET_30", "NET_15"),
    )


def test_resolve_weights_for_presets_and_custom() -> None:
    assert resolve_weights(ScoringPreset.BALANCED) == ScoringWeights(
        price=50, delivery=30, payment=20
    )
    assert resolve_weights(ScoringPreset.LOWEST_COST) == ScoringWeights(
        price=75, delivery=15, payment=10
    )
    assert resolve_weights(ScoringPreset.FASTEST_DELIVERY) == ScoringWeights(
        price=30, delivery=55, payment=15
    )
    custom = ScoringWeights(price=60, delivery=25, payment=15)
    assert resolve_weights(ScoringPreset.CUSTOM, custom) == custom


def test_rejects_invalid_custom_weights() -> None:
    with pytest.raises(ValueError):
        ScoringWeights(price=50, delivery=30, payment=10)
    with pytest.raises(ValueError):
        resolve_weights(ScoringPreset.CUSTOM, None)


def test_score_offer_single_winner_at_target_and_max_boundaries() -> None:
    rules = _rules()
    weights = resolve_weights(ScoringPreset.BALANCED)

    best = StructuredOffer(
        unit_price=155.0, delivery_days=1, payment_terms="NET_60", message="Best"
    )
    best_breakdown = score_offer(best, rules, weights)
    assert best_breakdown.price_score == 100.0
    assert best_breakdown.delivery_score == 100.0
    assert best_breakdown.payment_score == 100.0
    assert best_breakdown.composite_score == 100.0

    edge_max = StructuredOffer(
        unit_price=180.0, delivery_days=14, payment_terms="NET_15", message="Ceiling"
    )
    edge_breakdown = score_offer(edge_max, rules, weights)
    assert edge_breakdown.price_score == 0.0
    assert edge_breakdown.delivery_score == 0.0
    assert edge_breakdown.payment_score == 35.0
    assert edge_breakdown.composite_score == 7.0


def test_preset_changes_ranking_order_between_cheap_and_fast_vendors() -> None:
    rules = _rules()
    cheap_slow = VendorOfferCandidate(
        vendor_key="cheap_co",
        vendor_name="Cheap Co",
        offer=StructuredOffer(
            unit_price=161.0, delivery_days=12, payment_terms="NET_30", message="Low price"
        ),
    )
    pricy_fast = VendorOfferCandidate(
        vendor_key="fast_co",
        vendor_name="Fast Co",
        offer=StructuredOffer(
            unit_price=171.0, delivery_days=2, payment_terms="NET_30", message="Fast delivery"
        ),
    )

    lowest_cost_ranked = rank_compliant_offers(
        [cheap_slow, pricy_fast], rules, resolve_weights(ScoringPreset.LOWEST_COST)
    )
    assert lowest_cost_ranked[0].vendor_key == "cheap_co"
    assert lowest_cost_ranked[0].rank == 1
    assert lowest_cost_ranked[1].rank == 2

    fastest_ranked = rank_compliant_offers(
        [cheap_slow, pricy_fast], rules, resolve_weights(ScoringPreset.FASTEST_DELIVERY)
    )
    assert fastest_ranked[0].vendor_key == "fast_co"


def test_rank_empty_and_tie_breaker_ordering() -> None:
    rules = _rules()
    weights = resolve_weights(ScoringPreset.BALANCED)
    assert rank_compliant_offers([], rules, weights) == []

    v_b = VendorOfferCandidate(
        vendor_key="b",
        vendor_name="Vendor B",
        offer=StructuredOffer(
            unit_price=170.0, delivery_days=7, payment_terms="NET_30", message="B"
        ),
    )
    v_a = VendorOfferCandidate(
        vendor_key="a",
        vendor_name="Vendor A",
        offer=StructuredOffer(
            unit_price=170.0, delivery_days=7, payment_terms="NET_30", message="A"
        ),
    )
    ranked = rank_compliant_offers([v_b, v_a], rules, weights)
    assert [item.vendor_key for item in ranked] == ["a", "b"]


def test_preloaded_demo_scenarios_are_valid_and_lookup_works() -> None:
    demos = list_demo_scenarios()
    assert len(demos) >= 3
    for demo in demos:
        assert 2 <= len(demo.vendors) <= 4
        assert demo.buyer_rules.max_unit_price >= demo.buyer_rules.target_unit_price
        assert get_demo_scenario(demo.key).key == demo.key

    with pytest.raises(KeyError):
        get_demo_scenario("unknown-scenario")
