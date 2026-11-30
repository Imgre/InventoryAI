"""Оркестрация распознавания и обогащение AI-результата."""

from .recognition_service import (
    RecognitionInputError,
    RecognitionService,
)
from .result import RecognitionResultError, validate_result

__all__ = [
    "RecognitionInputError",
    "RecognitionResultError",
    "RecognitionService",
    "validate_result",
]
