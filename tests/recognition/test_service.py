"""Интеграционные unit-тесты оркестратора распознавания."""

from __future__ import annotations

import copy
from io import BytesIO
from uuid import UUID

import pytest
from PIL import Image

from services.recognition.src.service.recognition_service import (
    RecognitionInputError,
    RecognitionService,
)
from services.recognition.src.service.result import (
    RecognitionResultError,
    validate_result,
)
from services.recognition.src.types import (
    BBox,
    CaptureImage,
    CategoryGuess,
    CodeReading,
    ReferencePhoto,
    ScanObservation,
)


def pattern(seed: int = 0, dark: int = 0, size: int = 32) -> bytes:
    image = Image.new("RGB", (size, size), (255, 255, 255))
    pixels = image.load()
    for y in range(size):
        for x in range(size):
            if ((x // 4) + (y // 4) + seed) % 2:
                pixels[x, y] = (dark, dark, dark)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def detection(detection_id, capture_id, *, x=0.1):
    return {
        "detection_id": str(detection_id),
        "capture_id": str(capture_id),
        "category": "monitor",
        "bbox": {"x": x, "y": 0.1, "width": 0.2, "height": 0.2},
        "confidence": 0.9,
    }


def hypothesis(hypothesis_id, detection_ids, *, needs_review=True):
    return {
        "hypothesis_id": str(hypothesis_id),
        "detection_ids": [str(value) for value in detection_ids],
        "category": "monitor",
        "recognition_status": "unknown",
        "candidate_assets": [],
        "observed_code": None,
        "needs_review": needs_review,
        "defects": [],
    }


class FixedCodeReader:
    name = "fixed-reader"
    version = "test"

    def __init__(self, readings):
        self._readings = readings

    def read(self, capture):
        return self._readings


class FixedClassifier:
    name = "fixed-classifier"
    version = "test"

    def __init__(self, category, confidence):
        self.category = category
        self.confidence = confidence

    def classify(self, capture, bbox, fallback):
        return CategoryGuess(category=self.category, confidence=self.confidence)


class BrokenReader:
    name = "broken"
    version = "test"

    def read(self, capture):
        raise RuntimeError("model crashed")


def test_inventory_code_produces_single_suggestion(ids, make_draft, registry):
    result = RecognitionService().enrich(
        make_draft(),
        registry=registry,
        scans=[
            ScanObservation(
                code="inv mon 001",
                code_type="qr",
                capture_id=ids.capture_1,
            )
        ],
    )
    first, second = result["hypotheses"]
    assert first["recognition_status"] == "suggested"
    assert first["observed_code"] == "inv mon 001"
    assert first["candidate_assets"] == [
        {
            "asset_id": str(ids.asset_a),
            "basis": "inventory_number",
            "score": 1.0,
        }
    ]
    assert first["needs_review"] is True  # черновик уже требовал проверки

    assert second["recognition_status"] == "ambiguous"
    assert {candidate["asset_id"] for candidate in second["candidate_assets"]} == {
        str(ids.asset_b),
        str(ids.asset_c),
    }
    assert result["model_versions"]["recognition"] == "recognition-1.0.0"
    validate_result(result)


def test_exact_code_can_clear_review_flag_only_when_draft_allows(
    ids, make_draft, registry
):
    draft = make_draft(
        hypotheses=[
            hypothesis(ids.hypothesis_1, [ids.detection_1], needs_review=False)
        ]
    )
    result = RecognitionService().enrich(
        draft,
        registry=registry,
        scans=[
            ScanObservation(
                code="INV-MON-001", code_type="manual", capture_id=ids.capture_1
            )
        ],
    )
    assert result["hypotheses"][0]["needs_review"] is False


def test_unmatched_code_falls_back_and_warns(ids, make_draft, registry):
    result = RecognitionService().enrich(
        make_draft(),
        registry=registry,
        scans=[
            ScanObservation(
                code="INV-UNKNOWN-99",
                code_type="manual",
                capture_id=ids.capture_1,
            )
        ],
    )
    first = result["hypotheses"][0]
    assert first["observed_code"] == "INV-UNKNOWN-99"
    assert first["recognition_status"] == "ambiguous"
    assert all(
        candidate["basis"] == "category_context"
        for candidate in first["candidate_assets"]
    )
    assert any("не найден в реестре" in warning for warning in result["warnings"])


def test_code_without_capture_is_not_used(ids, make_draft, registry):
    result = RecognitionService().enrich(
        make_draft(),
        registry=registry,
        scans=[ScanObservation(code="INV-MON-001")],
    )
    assert result["hypotheses"][0]["observed_code"] is None
    assert any("не привязан к кадру" in warning for warning in result["warnings"])


def test_code_on_multi_object_capture_without_bbox_is_not_attributed(
    ids, make_draft, registry
):
    draft = make_draft(
        detections=[
            detection(ids.detection_1, ids.capture_1, x=0.1),
            detection(ids.detection_2, ids.capture_1, x=0.6),
        ],
        hypotheses=[
            hypothesis(ids.hypothesis_1, [ids.detection_1]),
            hypothesis(ids.hypothesis_2, [ids.detection_2]),
        ],
    )
    result = RecognitionService().enrich(
        draft,
        registry=registry,
        scans=[
            ScanObservation(
                code="INV-MON-001",
                code_type="manual",
                capture_id=ids.capture_1,
            )
        ],
    )
    assert all(
        item["observed_code"] is None for item in result["hypotheses"]
    )
    assert any(
        "нельзя отнести к одному" in warning for warning in result["warnings"]
    )


def test_codes_are_attached_by_bbox(ids, make_draft, registry):
    draft = make_draft(
        detections=[
            detection(ids.detection_1, ids.capture_1, x=0.1),
            detection(ids.detection_2, ids.capture_1, x=0.6),
        ],
        hypotheses=[
            hypothesis(ids.hypothesis_1, [ids.detection_1]),
            hypothesis(ids.hypothesis_2, [ids.detection_2]),
        ],
    )
    reader = FixedCodeReader(
        [
            CodeReading(
                capture_id=ids.capture_1,
                code="INV-MON-001",
                code_type="barcode",
                confidence=0.9,
                bbox=BBox(x=0.05, y=0.05, width=0.2, height=0.2),
            ),
            CodeReading(
                capture_id=ids.capture_1,
                code="INV-MON-002",
                code_type="barcode",
                confidence=0.9,
                bbox=BBox(x=0.55, y=0.05, width=0.2, height=0.2),
            ),
        ]
    )
    result = RecognitionService(code_reader=reader).enrich(
        draft,
        registry=registry,
        captures=[CaptureImage(capture_id=ids.capture_1, content=b"x")],
    )
    first, second = result["hypotheses"]
    assert first["observed_code"] == "INV-MON-001"
    assert first["candidate_assets"][0]["asset_id"] == str(ids.asset_a)
    assert second["observed_code"] == "INV-MON-002"
    assert second["candidate_assets"][0]["asset_id"] == str(ids.asset_b)


def test_several_different_codes_are_not_guessed(ids, make_draft, registry):
    reader = FixedCodeReader(
        [
            CodeReading(
                capture_id=ids.capture_1,
                code="INV-MON-001",
                code_type="ocr",
                confidence=0.8,
                bbox=BBox(x=0.1, y=0.1, width=0.2, height=0.2),
            ),
            CodeReading(
                capture_id=ids.capture_1,
                code="INV-MON-002",
                code_type="ocr",
                confidence=0.7,
                bbox=BBox(x=0.1, y=0.1, width=0.2, height=0.2),
            ),
        ]
    )
    result = RecognitionService(code_reader=reader).enrich(
        make_draft(),
        registry=registry,
        captures=[CaptureImage(capture_id=ids.capture_1, content=b"x")],
    )
    assert result["hypotheses"][0]["observed_code"] is None
    assert any("несколько разных кодов" in warning for warning in result["warnings"])


def test_classifier_refines_category_and_marks_counts(ids, make_draft, registry):
    count = {
        "group_id": None,
        "category": "monitor",
        "estimated_quantity": 1,
        "hypothesis_ids": [str(ids.hypothesis_1)],
        "needs_review": False,
        "comment": "",
    }
    draft = make_draft(
        hypotheses=[hypothesis(ids.hypothesis_1, [ids.detection_1])],
        counts=[count],
    )
    service = RecognitionService(
        classifier=FixedClassifier(category="table", confidence=0.9)
    )
    result = service.enrich(
        draft,
        registry=registry,
        captures=[
            CaptureImage(capture_id=ids.capture_1, content=pattern(seed=0))
        ],
    )
    assert result["hypotheses"][0]["category"] == "table"
    assert result["counts"][0]["needs_review"] is True
    assert any("уточнён" in warning for warning in result["warnings"])
    validate_result(result)


def test_low_confidence_classifier_does_not_change_category(
    ids, make_draft, registry
):
    service = RecognitionService(
        classifier=FixedClassifier(category="table", confidence=0.2)
    )
    result = service.enrich(
        make_draft(),
        registry=registry,
        captures=[
            CaptureImage(capture_id=ids.capture_1, content=pattern(seed=0))
        ],
    )
    assert result["hypotheses"][0]["category"] == "monitor"


def test_visual_similarity_uses_photo_bytes(ids, make_draft, registry):
    references = [
        ReferencePhoto(
            photo_id=UUID(int=101),
            asset_id=ids.asset_a,
            content=pattern(seed=0, dark=80),
        ),
        ReferencePhoto(
            photo_id=UUID(int=102),
            asset_id=ids.asset_b,
            content=pattern(seed=1),
        ),
    ]
    result = RecognitionService().enrich(
        make_draft(),
        registry=registry,
        captures=[
            CaptureImage(
                capture_id=ids.capture_1, content=pattern(seed=0)
            )
        ],
        reference_photos=references,
    )
    first = result["hypotheses"][0]
    assert first["recognition_status"] == "suggested"
    assert first["candidate_assets"][0]["asset_id"] == str(ids.asset_a)
    assert first["candidate_assets"][0]["basis"] == "visual_similarity"
    assert first["needs_review"] is True


def test_identical_sha_is_exact_visual_match(ids, make_draft, registry):
    result = RecognitionService().enrich(
        make_draft(),
        registry=registry,
        captures=[
            CaptureImage(capture_id=ids.capture_1, sha256="a" * 64)
        ],
        reference_photos=[
            ReferencePhoto(
                photo_id=UUID(int=103),
                asset_id=ids.asset_a,
                sha256="A" * 64,
            )
        ],
    )
    first = result["hypotheses"][0]
    assert first["candidate_assets"][0]["score"] == 1.0
    assert first["candidate_assets"][0]["basis"] == "visual_similarity"


def test_unreadable_images_warn_but_result_stays_valid(ids, make_draft, registry):
    result = RecognitionService().enrich(
        make_draft(),
        registry=registry,
        captures=[CaptureImage(capture_id=ids.capture_1, content=b"broken")],
        reference_photos=[
            ReferencePhoto(
                photo_id=UUID(int=104),
                asset_id=ids.asset_a,
                content=b"broken",
            )
        ],
    )
    assert any("Не удалось сравнить кадр" in warning for warning in result["warnings"])
    assert any(
        "Не удалось прочитать эталонное фото" in warning
        for warning in result["warnings"]
    )
    validate_result(result)


def test_broken_code_reader_does_not_crash(ids, make_draft, registry):
    result = RecognitionService(code_reader=BrokenReader()).enrich(
        make_draft(),
        registry=registry,
        captures=[CaptureImage(capture_id=ids.capture_1, content=b"x")],
    )
    assert any("Чтение кодов" in warning for warning in result["warnings"])
    validate_result(result)


def test_input_draft_is_not_mutated(ids, make_draft, registry):
    draft = make_draft()
    original = copy.deepcopy(draft)
    result = RecognitionService().enrich(
        draft,
        registry=registry,
        scans=[
            ScanObservation(
                code="INV-MON-001", code_type="manual", capture_id=ids.capture_1
            )
        ],
    )
    assert draft == original
    assert result["detections"] == draft["detections"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda draft, ids: draft["hypotheses"][0].update(
            {"detection_ids": [str(UUID(int=999))]}
        ),
        lambda draft, ids: draft["detections"][0].update({"category": "spaceship"}),
        lambda draft, ids: draft["detections"][0].update(
            {"bbox": {"x": 0.9, "y": 0.9, "width": 0.5, "height": 0.5}}
        ),
        lambda draft, ids: draft["hypotheses"][1].update(
            {"detection_ids": [str(ids.detection_1)]}
        ),
    ],
)
def test_invalid_input_is_rejected(ids, make_draft, registry, mutate):
    draft = make_draft()
    mutate(draft, ids)
    with pytest.raises(RecognitionInputError):
        RecognitionService().enrich(draft, registry=registry)


def test_missing_required_field_fails_safe(ids, make_draft, registry):
    draft = make_draft()
    draft["hypotheses"][0].pop("defects")
    with pytest.raises(RecognitionResultError):
        RecognitionService().enrich(draft, registry=registry)
