"""Протоколы локальных моделей OCR/VLM/visual matching.

Любая реализация подключается через конструктор ``RecognitionService``.
Модуль не требует конкретных весов и не обращается к внешним API.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from services.api.schemas import Category

from ..types import BBox, CaptureImage, CategoryGuess, CodeReading


@runtime_checkable
class CodeReader(Protocol):
    """Серверное чтение QR/штрихкодов и OCR номеров с кадра."""

    name: str
    version: str

    def read(self, capture: CaptureImage) -> Sequence[CodeReading]:
        """Вернуть все коды, прочитанные на кадре. Ошибки — исключением."""
        ...


@runtime_checkable
class ItemClassifier(Protocol):
    """VLM/классификатор типа предмета внутри bbox."""

    name: str
    version: str

    def classify(
        self, capture: CaptureImage, bbox: BBox, fallback: Category
    ) -> CategoryGuess | None:
        """Вернуть уточнённый тип или ``None``, если тип не определён."""
        ...


@runtime_checkable
class PhotoEmbedder(Protocol):
    """Перцептивный отпечаток изображения для поиска визуальных совпадений."""

    name: str
    version: str

    def fingerprint(self, content: bytes) -> int:
        """Отпечаток кадра; одинаковый тип для всех изображений."""
        ...

    def similarity(self, left: int, right: int) -> float:
        """Сходство двух отпечатков в диапазоне 0..1."""
        ...
