"""Сопоставление с реестром: приоритет доказательств и ambiguous."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from services.recognition.src.matching import (
    Matcher,
    MatchThresholds,
    RegistryIndex,
)
from services.recognition.src.types import RegistryAsset


def asset(number: str, category: str = "monitor", serial: str | None = None):
    return RegistryAsset(
        id=uuid4(),
        inventory_number=number,
        category=category,
        name=f"Item {number}",
        serial_number=serial,
    )


def test_unique_inventory_number_is_suggested_without_review():
    item = asset("INV-001")
    result = Matcher(RegistryIndex([item])).match(
        code="inv 001", category="monitor", visual_scores={}
    )
    assert result.status == "suggested"
    assert result.basis == "inventory_number"
    assert result.candidates[0].asset_id == item.id
    assert result.candidates[0].score == 1.0
    assert result.needs_review is False


def test_serial_number_is_a_slightly_weaker_basis():
    item = asset("INV-001", serial="SN-77")
    result = Matcher(RegistryIndex([item])).match(
        code="SN-77", category="monitor", visual_scores={}
    )
    assert result.status == "suggested"
    assert result.basis == "serial_number"
    assert result.candidates[0].score == 0.95


def test_duplicate_inventory_numbers_are_ambiguous():
    first = asset("INV-001")
    second = asset("INV-001")
    result = Matcher(RegistryIndex([first, second])).match(
        code="INV-001", category="monitor", visual_scores={}
    )
    assert result.status == "ambiguous"
    assert len(result.candidates) == 2
    assert result.needs_review is True


def test_visual_similarity_suggests_but_requires_review():
    item = asset("INV-001")
    result = Matcher(RegistryIndex([item])).match(
        code=None, category="monitor", visual_scores={item.id: 0.92}
    )
    assert result.status == "suggested"
    assert result.basis == "visual_similarity"
    assert result.needs_review is True


def test_close_visual_candidates_are_ambiguous():
    first = asset("INV-001")
    second = asset("INV-002")
    result = Matcher(RegistryIndex([first, second])).match(
        code=None,
        category="monitor",
        visual_scores={first.id: 0.92, second.id: 0.90},
    )
    assert result.status == "ambiguous"
    assert result.basis == "visual_similarity"


def test_clear_visual_leader_is_suggested():
    first = asset("INV-001")
    second = asset("INV-002")
    result = Matcher(RegistryIndex([first, second])).match(
        code=None,
        category="monitor",
        visual_scores={first.id: 0.95, second.id: 0.80},
    )
    assert result.status == "suggested"
    assert result.candidates[0].asset_id == first.id


def test_category_context_with_several_assets_is_ambiguous():
    items = [asset("INV-001"), asset("INV-002"), asset("INV-003")]
    result = Matcher(RegistryIndex(items)).match(
        code=None, category="monitor", visual_scores={}
    )
    assert result.status == "ambiguous"
    assert result.basis == "category_context"
    assert len(result.candidates) == 3
    assert all(item.score == 0.4 for item in result.candidates)


def test_single_category_candidate_is_suggested_with_review():
    item = asset("INV-001")
    result = Matcher(RegistryIndex([item])).match(
        code=None, category="monitor", visual_scores={}
    )
    assert result.status == "suggested"
    assert result.basis == "category_context"
    assert result.needs_review is True


def test_claimed_asset_is_suppressed():
    item = asset("INV-001")
    result = Matcher(RegistryIndex([item])).match(
        code="INV-001", category="monitor", visual_scores={}, claimed={item.id}
    )
    assert result.status == "unknown"
    assert result.candidates == ()
    assert [candidate.asset_id for candidate in result.suppressed] == [item.id]


def test_visual_score_below_threshold_falls_back_to_category():
    item = asset("INV-001")
    result = Matcher(RegistryIndex([item])).match(
        code=None, category="monitor", visual_scores={item.id: 0.5}
    )
    assert result.basis == "category_context"


def test_empty_registry_is_unknown():
    result = Matcher(RegistryIndex([])).match(
        code="INV-001", category="monitor", visual_scores={}
    )
    assert result.status == "unknown"
    assert result.candidates == ()
    assert result.basis is None


def test_candidate_limit_is_applied():
    items = [asset(f"INV-{index:03d}") for index in range(5)]
    matcher = Matcher(RegistryIndex(items), MatchThresholds(max_candidates=2))
    result = matcher.match(code=None, category="monitor", visual_scores={})
    assert len(result.candidates) == 2


def test_invalid_thresholds_are_rejected():
    with pytest.raises(ValueError):
        MatchThresholds(visual_min_score=2)


def test_unknown_asset_in_visual_scores_is_ignored():
    item = asset("INV-001")
    result = Matcher(RegistryIndex([item])).match(
        code=None, category="monitor", visual_scores={UUID(int=99): 1.0}
    )
    assert result.basis == "category_context"
