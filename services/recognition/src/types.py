"""Внутренние типы модуля распознавания.

Категории и статусы импортируются из публичных контрактов проекта, чтобы не
заводить второй набор enum. Все идентификаторы — UUID, координаты bbox —
нормализованы относительно исходного кадра.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from services.api.schemas import Category

CodeType = Literal["qr", "barcode", "ocr", "manual"]
RecognitionStatus = Literal["suggested", "ambiguous", "unknown"]
CandidateBasis = Literal[
    "inventory_number",
    "serial_number",
    "visual_similarity",
    "category_context",
]

CATEGORIES: frozenset[str] = frozenset(
    ("chair", "table", "monitor", "computer", "projector", "printer", "other")
)


@dataclass(frozen=True)
class BBox:
    """Нормализованный прямоугольник; ``x, y`` — левый верхний угол."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        values = (self.x, self.y, self.width, self.height)
        if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in values):
            raise ValueError("bbox must contain finite numbers")
        if not 0 <= self.x <= 1 or not 0 <= self.y <= 1:
            raise ValueError("bbox origin must be inside the image")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("bbox width and height must be positive")
        if self.x + self.width > 1 + 1e-9 or self.y + self.height > 1 + 1e-9:
            raise ValueError("bbox must not extend past the image")

    def overlaps(self, other: BBox) -> bool:
        """True, если прямоугольники пересекаются с ненулевой площадью."""
        left = max(self.x, other.x)
        top = max(self.y, other.y)
        right = min(self.x + self.width, other.x + other.width)
        bottom = min(self.y + self.height, other.y + other.height)
        return right > left and bottom > top

    def to_json(self) -> dict[str, float]:
        return {
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class Detection:
    """Детекция CV-модуля; владелец данных — ``services/vision``."""

    detection_id: UUID
    capture_id: UUID
    category: Category
    bbox: BBox
    confidence: float | None = None


@dataclass(frozen=True)
class RegistryAsset:
    """Карточка ОС из неизменяемого снимка учётного состава (snapshot)."""

    id: UUID
    inventory_number: str
    category: Category
    name: str
    model: str | None = None
    serial_number: str | None = None
    room_id: UUID | None = None


@dataclass(frozen=True)
class CaptureImage:
    """Синхронизированный кадр: SHA-256 из БД и, если доступны, байты."""

    capture_id: UUID
    sha256: str = ""
    content: bytes | None = None


@dataclass(frozen=True)
class ReferencePhoto:
    """Эталонное фото ОС для визуального сравнения."""

    photo_id: UUID
    asset_id: UUID
    sha256: str = ""
    content: bytes | None = None


@dataclass(frozen=True)
class ScanObservation:
    """Код, прочитанный клиентом (QR/штрихкод/OCR/ручной ввод)."""

    code: str
    code_type: CodeType = "manual"
    capture_id: UUID | None = None


@dataclass(frozen=True)
class CodeReading:
    """Нормализованное чтение кода, привязанное к кадру."""

    capture_id: UUID
    code: str
    code_type: CodeType
    confidence: float | None = None
    bbox: BBox | None = None


@dataclass(frozen=True)
class CategoryGuess:
    """Тип предмета по версии VLM/классификатора."""

    category: Category
    confidence: float | None = None


@dataclass(frozen=True)
class Candidate:
    """Возможное соответствие карточке ОС. Это не подтверждение."""

    asset_id: UUID
    basis: CandidateBasis
    score: float | None


@dataclass(frozen=True)
class MatchResult:
    """Итог сопоставления одного наблюдения с реестром."""

    status: RecognitionStatus
    candidates: tuple[Candidate, ...]
    needs_review: bool
    basis: CandidateBasis | None = None
    suppressed: tuple[Candidate, ...] = ()
