"""Внутренние интерфейсы моделей распознавания.

Веса моделей выбираются после PoC (SPEC, раздел 3). До этого модуль работает
с безопасными baseline-реализациями: коды берутся из клиентских сканов,
тип — из детекции CV, визуальное сходство — из перцептивного хеша.
"""

from .base import CodeReader, ItemClassifier, PhotoEmbedder
from .baseline import (
    DetectorCategoryClassifier,
    NullCodeReader,
    OcrCodeReader,
    PerceptualHashEmbedder,
)

__all__ = [
    "CodeReader",
    "DetectorCategoryClassifier",
    "ItemClassifier",
    "NullCodeReader",
    "OcrCodeReader",
    "PerceptualHashEmbedder",
    "PhotoEmbedder",
]
