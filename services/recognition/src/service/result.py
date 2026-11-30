"""Загрузка контракта и проверка AI-результата.

Вывод модели может быть повреждён или подделан. Перед возвратом результата
он проверяется по ``contracts/ai-result.schema.json``; при несоответствии
вызывающий код обязан зафиксировать безопасный статус ``failed``, а не
отдавать угаданный результат.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

SCHEMA_RELATIVE_PATH = Path("contracts/ai-result.schema.json")


class RecognitionResultError(RuntimeError):
    """Результат распознавания не соответствует контракту."""


def default_schema_path() -> Path:
    # services/recognition/src/service/result.py -> корень репозитория
    return Path(__file__).resolve().parents[4] / SCHEMA_RELATIVE_PATH


@lru_cache(maxsize=4)
def load_result_schema(path: Path | None = None) -> dict[str, Any]:
    schema_path = path or default_schema_path()
    with schema_path.open(encoding="utf-8") as stream:
        return json.load(stream)


@lru_cache(maxsize=4)
def _validator(path: Path | None = None) -> Draft202012Validator:
    return Draft202012Validator(
        load_result_schema(path), format_checker=FormatChecker()
    )


def validate_result(result: Any, *, schema_path: Path | None = None) -> None:
    """Проверить полный AI-результат; бросить ``RecognitionResultError``."""
    try:
        _validator(schema_path).validate(result)
    except ValidationError as exc:
        location = "/".join(str(part) for part in exc.absolute_path) or "<root>"
        raise RecognitionResultError(
            f"AI result violates the contract at {location}: {exc.message}"
        ) from exc
