"""Коды: каноническая форма, разбор OCR и безопасные отбраковки."""

from __future__ import annotations

from uuid import UUID

import pytest

from services.recognition.src.codes import (
    canonical_code,
    code_tokens,
    display_code,
    is_plausible_code,
)
from services.recognition.src.providers import OcrCodeReader
from services.recognition.src.types import CaptureImage

CAPTURE = CaptureImage(capture_id=UUID(int=3), content=b"x")


def test_canonical_code_maps_homoglyphs_and_separators():
    assert canonical_code(" инв-АВС 123 ") == "ИНВABC123"
    assert canonical_code("inv_mon/001") == "INVMON001"
    assert canonical_code("  ") == ""


def test_display_code_keeps_original_spelling_but_trims():
    assert display_code("  АВС\t123 \n") == "АВС 123"
    assert len(display_code("x" * 500)) == 256


def test_code_tokens_extracts_numbers_and_skips_words():
    text = "Инвентарный номер: АВС-1234; серийный SN 5566. Стол, стул."
    assert code_tokens(text) == ["АВС-1234", "5566"]


def test_code_tokens_requires_a_digit_and_minimum_length():
    assert code_tokens("Стул 12 монитор AB") == []
    assert code_tokens("код 1234") == ["1234"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("INV-001", True),
        ("1234", True),
        ("123", False),
        ("AB", False),
        ("стул", False),
        ("", False),
    ],
)
def test_is_plausible_code(value, expected):
    assert is_plausible_code(value) is expected


def test_ocr_reader_returns_typed_readings_from_raw_text():
    reader = OcrCodeReader(
        lambda content: "Инв. № INV-77 / серийный 88-99",
        name="fake-ocr",
        version="t1",
        confidence=0.7,
    )
    readings = reader.read(CAPTURE)
    assert [reading.code for reading in readings] == ["INV-77", "88-99"]
    assert {reading.code_type for reading in readings} == {"ocr"}
    assert {reading.capture_id for reading in readings} == {CAPTURE.capture_id}
    assert {reading.confidence for reading in readings} == {0.7}


def test_ocr_reader_returns_nothing_without_image_bytes():
    reader = OcrCodeReader(lambda content: "INV-001")
    assert reader.read(CaptureImage(capture_id=CAPTURE.capture_id)) == ()
