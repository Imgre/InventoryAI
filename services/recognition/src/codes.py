"""Нормализация кодов и разбор сырого OCR-текста.

Инвентарные и серийные номера — человекочитаемые строки, а не primary key.
Для сравнения используется каноническая форма: верхний регистр, без
разделителей, с заменой визуально совпадающих кириллических букв на латиницу.
Исходное написание сохраняется в ``observed_code`` результата.
"""

from __future__ import annotations

import re

# Только буквы, которые в шрифтах неотличимы от латинских. Замена нужна,
# потому что OCR путает кириллицу и латиницу в номерах вида ``АВС-123``.
_CONFUSABLES = str.maketrans(
    {
        "А": "A",
        "В": "B",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "У": "Y",
        "Х": "X",
    }
)
_SEPARATORS = re.compile(r"[\s\-_/\\.,:;]+")
_TOKEN = re.compile(r"[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9\-_/.]*")
_EDGES = "._-/"

MIN_CANONICAL_LENGTH = 3
MIN_DIGITS_ONLY_LENGTH = 4
MIN_MIXED_LENGTH = 3


def canonical_code(value: str) -> str:
    """Ключ сравнения номеров: ``" инв-АВС 123 "`` → ``"ИНВABC123"``."""
    if not isinstance(value, str):
        raise TypeError("code must be a string")
    normalized = value.strip().translate(_CONFUSABLES).upper()
    return _SEPARATORS.sub("", normalized)


def display_code(value: str) -> str:
    """Аккуратное исходное написание для ``observed_code``."""
    if not isinstance(value, str):
        raise TypeError("code must be a string")
    return " ".join(value.split())[:256]


def code_tokens(text: str) -> list[str]:
    """Выделить из OCR-текста правдоподобные номера.

    Слишком короткие токены и обычные слова без цифр отбрасываются, чтобы не
    превращать любой текст с фотографии в «инвентарный номер».
    """
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN.finditer(text):
        token = match.group(0).strip(_EDGES)
        canonical = canonical_code(token)
        if len(canonical) < MIN_CANONICAL_LENGTH:
            continue
        if canonical.isdigit() and len(canonical) < MIN_DIGITS_ONLY_LENGTH:
            continue
        if not any(char.isdigit() for char in canonical):
            continue
        if len(canonical) < MIN_MIXED_LENGTH:
            continue
        if canonical in seen:
            continue
        seen.add(canonical)
        tokens.append(display_code(token))
    return tokens


def is_plausible_code(value: str) -> bool:
    """Проверка одного кода, введённого вручную или прочитанного сканером."""
    try:
        canonical = canonical_code(value)
    except (TypeError, ValueError):
        return False
    if len(canonical) < MIN_CANONICAL_LENGTH:
        return False
    if canonical.isdigit() and len(canonical) < MIN_DIGITS_ONLY_LENGTH:
        return False
    return any(char.isdigit() for char in canonical)
