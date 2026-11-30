"""Сопоставление наблюдения с учётным реестром.

Порядок доказательств: точный инвентарный номер → серийный номер →
визуальное сходство → только контекст категории. Совпадение по фото или типу
никогда не считается подтверждением конкретного экземпляра: при нескольких
близких кандидатах результат остаётся ``ambiguous``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from uuid import UUID

from services.api.schemas import Category

from .codes import canonical_code
from .types import (
    Candidate,
    CandidateBasis,
    MatchResult,
    RecognitionStatus,
    RegistryAsset,
)


@dataclass(frozen=True)
class MatchThresholds:
    inventory_score: float = 1.0
    serial_score: float = 0.95
    visual_min_score: float = 0.78
    category_context_score: float = 0.4
    max_candidates: int = 3
    ambiguous_margin: float = 0.05

    def __post_init__(self) -> None:
        for name in (
            "inventory_score",
            "serial_score",
            "visual_min_score",
            "category_context_score",
        ):
            value = getattr(self, name)
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be in 0..1")
        if not 0 <= self.ambiguous_margin <= 1:
            raise ValueError("ambiguous_margin must be in 0..1")
        if self.max_candidates < 1:
            raise ValueError("max_candidates must be positive")


class RegistryIndex:
    """Индексы неизменяемого snapshot реестра для поиска кандидатов."""

    def __init__(self, assets: Iterable[RegistryAsset]) -> None:
        self.assets = tuple(assets)
        self._by_id: dict[UUID, RegistryAsset] = {}
        self._by_inventory: dict[str, list[RegistryAsset]] = defaultdict(list)
        self._by_serial: dict[str, list[RegistryAsset]] = defaultdict(list)
        self._by_category: dict[Category, list[RegistryAsset]] = defaultdict(list)

        for asset in self.assets:
            self._by_id[asset.id] = asset
            self._by_category[asset.category].append(asset)
            inventory = canonical_code(asset.inventory_number)
            if inventory:
                self._by_inventory[inventory].append(asset)
            if asset.serial_number:
                serial = canonical_code(asset.serial_number)
                if serial:
                    self._by_serial[serial].append(asset)

    def get(self, asset_id: UUID) -> RegistryAsset | None:
        return self._by_id.get(asset_id)

    def by_inventory(self, code: str) -> list[RegistryAsset]:
        return self._by_inventory.get(canonical_code(code), [])

    def by_serial(self, code: str) -> list[RegistryAsset]:
        return self._by_serial.get(canonical_code(code), [])

    def by_category(self, category: Category) -> list[RegistryAsset]:
        return self._by_category.get(category, [])


class Matcher:
    def __init__(
        self, index: RegistryIndex, thresholds: MatchThresholds | None = None
    ) -> None:
        self.index = index
        self.thresholds = thresholds or MatchThresholds()

    def match(
        self,
        *,
        code: str | None,
        category: Category,
        visual_scores: Mapping[UUID, float],
        claimed: AbstractSet[UUID] = frozenset(),
    ) -> MatchResult:
        candidates, basis = self._candidates(code, category, visual_scores)
        suppressed = tuple(c for c in candidates if c.asset_id in claimed)
        available = [c for c in candidates if c.asset_id not in claimed]
        if not available:
            return MatchResult(
                status="unknown",
                candidates=(),
                needs_review=True,
                basis=basis,
                suppressed=suppressed,
            )

        status = self._status(basis, available)
        needs_review = status != "suggested" or basis in (
            "visual_similarity",
            "category_context",
        )
        return MatchResult(
            status=status,
            candidates=tuple(available),
            needs_review=needs_review,
            basis=basis,
            suppressed=suppressed,
        )

    def _candidates(
        self,
        code: str | None,
        category: Category,
        visual_scores: Mapping[UUID, float],
    ) -> tuple[list[Candidate], CandidateBasis | None]:
        if code:
            basis, assets = self._by_code(code)
            if assets:
                return self._rank(
                    Candidate(asset.id, basis, self._code_score(basis))
                    for asset in assets
                ), basis

        visual = [
            Candidate(asset_id, "visual_similarity", round(score, 6))
            for asset_id, score in visual_scores.items()
            if score >= self.thresholds.visual_min_score
            and self.index.get(asset_id) is not None
        ]
        if visual:
            return self._rank(visual), "visual_similarity"

        contextual = [
            Candidate(asset.id, "category_context", self.thresholds.category_context_score)
            for asset in self.index.by_category(category)
        ]
        if contextual:
            return self._rank(contextual), "category_context"
        return [], None

    def _by_code(self, code: str) -> tuple[CandidateBasis, list[RegistryAsset]]:
        if assets := self.index.by_inventory(code):
            return "inventory_number", assets
        if assets := self.index.by_serial(code):
            return "serial_number", assets
        return "inventory_number", []

    def _code_score(self, basis: CandidateBasis) -> float:
        if basis == "serial_number":
            return self.thresholds.serial_score
        return self.thresholds.inventory_score

    def _rank(self, candidates: Iterable[Candidate]) -> list[Candidate]:
        best: dict[UUID, Candidate] = {}
        for candidate in candidates:
            current = best.get(candidate.asset_id)
            if current is None or (candidate.score or 0) > (current.score or 0):
                best[candidate.asset_id] = candidate
        ordered = sorted(
            best.values(), key=lambda c: (-(c.score or 0), str(c.asset_id))
        )
        return ordered[: self.thresholds.max_candidates]

    def _status(
        self, basis: CandidateBasis | None, candidates: list[Candidate]
    ) -> RecognitionStatus:
        if basis in ("inventory_number", "serial_number"):
            return "suggested" if len(candidates) == 1 else "ambiguous"
        if len(candidates) > 1:
            top, second = candidates[0], candidates[1]
            gap = (top.score or 0) - (second.score or 0)
            if gap <= self.thresholds.ambiguous_margin:
                return "ambiguous"
            return "suggested"
        return "suggested"
