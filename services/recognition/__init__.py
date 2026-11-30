"""Распознавание типов, OCR номеров и сопоставление с реестром.

Публичная точка входа — :class:`RecognitionService`. Модуль не поднимает
собственный API и не меняет официальный реестр: его результат — предложения
в формате ``contracts/ai-result.schema.json``.
"""

from .src.service.recognition_service import RecognitionService

__all__ = ["RecognitionService"]
