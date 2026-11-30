"""Оркестрация OCR/VLM/visual matching.

``RecognitionService.enrich`` дополняет уже собранный AI-результат: типы
предметов, прочитанные коды, кандидатов из реестра и статус распознавания.
Детекции, подсчёты и фотоверификация принадлежат другим модулям и не
пересчитываются. Любая ошибка входа или несоответствие контракту приводит к
безопасному исключению, а не к «угаданному» результату.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, cast
from uuid import UUID

from services.api.schemas import Category

from ..codes import canonical_code, display_code, is_plausible_code
from ..matching import Matcher, MatchThresholds, RegistryIndex
from ..providers import (
    CodeReader,
    DetectorCategoryClassifier,
    ItemClassifier,
    NullCodeReader,
    PerceptualHashEmbedder,
    PhotoEmbedder,
)
from ..types import (
    CATEGORIES,
    BBox,
    CaptureImage,
    CodeReading,
    Detection,
    MatchResult,
    ReferencePhoto,
    RegistryAsset,
    ScanObservation,
)
from .result import validate_result


class RecognitionInputError(ValueError):
    """Входные данные распознавания некорректны или противоречивы."""


class RecognitionService:
    name = "recognition"
    version = "1.0.0"

    def __init__(
        self,
        *,
        code_reader: CodeReader | None = None,
        classifier: ItemClassifier | None = None,
        embedder: PhotoEmbedder | None = None,
        thresholds: MatchThresholds | None = None,
        min_code_confidence: float = 0.4,
        min_classification_confidence: float = 0.5,
    ) -> None:
        if not 0 <= min_code_confidence <= 1:
            raise ValueError("min_code_confidence must be in 0..1")
        if not 0 <= min_classification_confidence <= 1:
            raise ValueError("min_classification_confidence must be in 0..1")
        self.code_reader = code_reader or NullCodeReader()
        self.classifier = classifier or DetectorCategoryClassifier()
        self.embedder = embedder or PerceptualHashEmbedder()
        self.thresholds = thresholds or MatchThresholds()
        self.min_code_confidence = min_code_confidence
        self.min_classification_confidence = min_classification_confidence

    def enrich(
        self,
        draft: Mapping[str, Any],
        *,
        registry: Sequence[RegistryAsset],
        captures: Sequence[CaptureImage] = (),
        reference_photos: Sequence[ReferencePhoto] = (),
        scans: Sequence[ScanObservation] = (),
    ) -> dict[str, Any]:
        """Вернуть копию AI-результата с предложениями распознавания."""
        result = copy.deepcopy(dict(draft))
        warnings = self._warnings(result)
        detections = self._parse_detections(result.get("detections"))
        hypotheses = result.get("hypotheses")
        if not isinstance(hypotheses, list):
            raise RecognitionInputError("hypotheses must be a list")

        index = RegistryIndex(registry)
        matcher = Matcher(index, self.thresholds)
        captures_by_id = {capture.capture_id: capture for capture in captures}
        readings = self._collect_readings(captures, scans, warnings)
        attached = self._attach_readings(detections, readings, warnings)
        visual_scores = self._visual_scores(
            detections, captures_by_id, reference_photos, index, warnings
        )

        claimed: set[UUID] = set()
        reclassified: set[str] = set()
        seen_detections: set[UUID] = set()

        for position, hypothesis in enumerate(hypotheses):
            if not isinstance(hypothesis, dict):
                raise RecognitionInputError(
                    f"hypothesis at index {position} must be an object"
                )
            hyp_id, det_ids, category = self._parse_hypothesis(
                hypothesis, position, detections, seen_detections
            )
            codes = self._hypothesis_codes(det_ids, attached)
            observed_code, match_code = self._observed_code(
                str(hyp_id), codes, warnings
            )
            category = self._refine_category(
                hyp_id, det_ids, detections, captures_by_id, category, warnings
            )
            if category != hypothesis.get("category"):
                hypothesis["category"] = category
                reclassified.add(str(hyp_id))

            match = matcher.match(
                code=match_code,
                category=category,
                visual_scores=visual_scores,
                claimed=claimed,
            )
            self._report_match(hyp_id, observed_code, match, index, warnings)
            self._apply_match(hypothesis, observed_code, match)
            if match.status == "suggested" and len(match.candidates) == 1:
                claimed.add(match.candidates[0].asset_id)

        if reclassified:
            self._invalidate_counts(result, reclassified, warnings)

        result["warnings"] = warnings
        result["model_versions"] = self._model_versions(result)
        validate_result(result)
        return result

    def _warnings(self, result: dict[str, Any]) -> list[str]:
        raw = result.get("warnings", [])
        if not isinstance(raw, list):
            raise RecognitionInputError("warnings must be a list")
        return [str(item) for item in raw]

    def _parse_detections(self, raw: Any) -> dict[UUID, Detection]:
        if not isinstance(raw, list):
            raise RecognitionInputError("detections must be a list")
        detections: dict[UUID, Detection] = {}
        for position, item in enumerate(raw):
            if not isinstance(item, Mapping):
                raise RecognitionInputError(
                    f"detection at index {position} must be an object"
                )
            try:
                category = item["category"]
                if category not in CATEGORIES:
                    raise ValueError(f"unknown category {category!r}")
                confidence = item.get("confidence")
                if confidence is not None:
                    confidence = float(confidence)
                    if not 0 <= confidence <= 1:
                        raise ValueError("confidence must be in 0..1")
                bbox = item["bbox"]
                detection = Detection(
                    detection_id=self._uuid(item["detection_id"], "detection_id"),
                    capture_id=self._uuid(item["capture_id"], "capture_id"),
                    category=category,
                    bbox=BBox(
                        x=float(bbox["x"]),
                        y=float(bbox["y"]),
                        width=float(bbox["width"]),
                        height=float(bbox["height"]),
                    ),
                    confidence=confidence,
                )
            except (KeyError, TypeError, ValueError, RecognitionInputError) as exc:
                raise RecognitionInputError(
                    f"invalid detection at index {position}: {exc}"
                ) from exc
            if detection.detection_id in detections:
                raise RecognitionInputError(
                    f"duplicate detection {detection.detection_id}"
                )
            detections[detection.detection_id] = detection
        return detections

    def _parse_hypothesis(
        self,
        hypothesis: dict[str, Any],
        position: int,
        detections: Mapping[UUID, Detection],
        seen_detections: set[UUID],
    ) -> tuple[UUID, list[UUID], Category]:
        try:
            hyp_id = self._uuid(hypothesis["hypothesis_id"], "hypothesis_id")
            raw_ids = hypothesis["detection_ids"]
            category = hypothesis["category"]
            if not isinstance(raw_ids, list) or not raw_ids:
                raise ValueError("detection_ids must be a non-empty list")
            if category not in CATEGORIES:
                raise ValueError(f"unknown category {category!r}")
            det_ids = [
                self._uuid(value, "detection_ids[]") for value in raw_ids
            ]
        except (KeyError, TypeError, ValueError, RecognitionInputError) as exc:
            raise RecognitionInputError(
                f"invalid hypothesis at index {position}: {exc}"
            ) from exc
        if len(set(det_ids)) != len(det_ids):
            raise RecognitionInputError(
                f"hypothesis {hyp_id} repeats a detection id"
            )
        for det_id in det_ids:
            if det_id not in detections:
                raise RecognitionInputError(
                    f"hypothesis {hyp_id} references unknown detection {det_id}"
                )
            if det_id in seen_detections:
                raise RecognitionInputError(
                    f"detection {det_id} belongs to more than one hypothesis"
                )
            seen_detections.add(det_id)
        return hyp_id, det_ids, cast(Category, category)

    def _collect_readings(
        self,
        captures: Sequence[CaptureImage],
        scans: Sequence[ScanObservation],
        warnings: list[str],
    ) -> dict[UUID, list[CodeReading]]:
        collected: dict[UUID, dict[str, CodeReading]] = defaultdict(dict)
        for capture in captures:
            try:
                readings = self.code_reader.read(capture)
            except Exception as exc:  # noqa: BLE001 - модель не должна ронять анализ
                warnings.append(
                    f"Чтение кодов на кадре {capture.capture_id} не удалось "
                    f"({type(exc).__name__})."
                )
                continue
            for reading in readings:
                self._add_reading(
                    collected, capture.capture_id, reading, warnings
                )

        for scan in scans:
            if not isinstance(scan.code, str):
                warnings.append(
                    "Скан с нестроковым кодом отброшен."
                )
                continue
            if not is_plausible_code(scan.code):
                warnings.append(
                    f"Код «{display_code(scan.code)}» отброшен как неправдоподобный."
                )
                continue
            if scan.capture_id is None:
                warnings.append(
                    f"Код «{display_code(scan.code)}» не привязан к кадру и "
                    "не использован для сопоставления."
                )
                continue
            self._add_reading(
                collected,
                scan.capture_id,
                CodeReading(
                    capture_id=scan.capture_id,
                    code=scan.code,
                    code_type=scan.code_type,
                    confidence=1.0,
                ),
                warnings,
            )
        return {
            capture_id: list(by_code.values())
            for capture_id, by_code in collected.items()
        }

    def _add_reading(
        self,
        collected: dict[UUID, dict[str, CodeReading]],
        capture_id: UUID,
        reading: CodeReading,
        warnings: list[str],
    ) -> None:
        if reading.capture_id != capture_id:
            reading = CodeReading(
                capture_id=capture_id,
                code=reading.code,
                code_type=reading.code_type,
                confidence=reading.confidence,
                bbox=reading.bbox,
            )
        if reading.code_type not in ("qr", "barcode", "ocr", "manual"):
            warnings.append(
                f"Код на кадре {capture_id} имеет неизвестный тип "
                f"«{reading.code_type}» и отброшен."
            )
            return
        if not isinstance(reading.code, str):
            warnings.append(
                f"Код на кадре {capture_id} имеет нестроковое значение и "
                "отброшен."
            )
            return
        if not is_plausible_code(reading.code):
            warnings.append(
                f"Код «{display_code(reading.code)}» на кадре {capture_id} "
                "отброшен как неправдоподобный."
            )
            return
        if (
            reading.confidence is not None
            and reading.confidence < self.min_code_confidence
        ):
            warnings.append(
                f"Код «{display_code(reading.code)}» на кадре {capture_id} "
                "отброшен из-за низкой уверенности."
            )
            return
        key = canonical_code(reading.code)
        current = collected[capture_id].get(key)
        if current is None or (reading.confidence or 0) > (current.confidence or 0):
            collected[capture_id][key] = reading

    def _attach_readings(
        self,
        detections: Mapping[UUID, Detection],
        readings: Mapping[UUID, Sequence[CodeReading]],
        warnings: list[str],
    ) -> dict[UUID, tuple[CodeReading, ...]]:
        per_capture: dict[UUID, list[Detection]] = defaultdict(list)
        for detection in detections.values():
            per_capture[detection.capture_id].append(detection)

        attached: dict[UUID, list[CodeReading]] = defaultdict(list)
        for capture_id, capture_readings in readings.items():
            capture_detections = per_capture.get(capture_id, [])
            for reading in capture_readings:
                if reading.bbox is not None:
                    targets = [
                        detection
                        for detection in capture_detections
                        if detection.bbox.overlaps(reading.bbox)
                    ]
                    if not targets:
                        warnings.append(
                            f"Код «{display_code(reading.code)}» не попал ни в "
                            "одну детекцию кадра."
                        )
                    for detection in targets:
                        attached[detection.detection_id].append(reading)
                elif len(capture_detections) == 1:
                    attached[capture_detections[0].detection_id].append(reading)
                elif capture_detections:
                    warnings.append(
                        f"Код «{display_code(reading.code)}» на кадре с "
                        "несколькими предметами нельзя отнести к одному из них."
                    )
        return {key: tuple(value) for key, value in attached.items()}

    def _hypothesis_codes(
        self, det_ids: Sequence[UUID], attached: Mapping[UUID, Sequence[CodeReading]]
    ) -> list[CodeReading]:
        by_code: dict[str, CodeReading] = {}
        for det_id in det_ids:
            for reading in attached.get(det_id, ()):
                key = canonical_code(reading.code)
                current = by_code.get(key)
                if current is None or (reading.confidence or 0) > (
                    current.confidence or 0
                ):
                    by_code[key] = reading
        return list(by_code.values())

    def _observed_code(
        self, hyp_id: str, codes: Sequence[CodeReading], warnings: list[str]
    ) -> tuple[str | None, str | None]:
        if not codes:
            return None, None
        if len(codes) > 1:
            warnings.append(
                f"Для предмета {hyp_id} прочитано несколько разных кодов; "
                "сопоставление по коду не применялось."
            )
            return None, None
        code = display_code(codes[0].code)
        return code, code

    def _refine_category(
        self,
        hyp_id: UUID,
        det_ids: Sequence[UUID],
        detections: Mapping[UUID, Detection],
        captures: Mapping[UUID, CaptureImage],
        category: Category,
        warnings: list[str],
    ) -> Category:
        for det_id in det_ids:
            detection = detections[det_id]
            capture = captures.get(detection.capture_id)
            if capture is None or capture.content is None:
                continue
            try:
                guess = self.classifier.classify(
                    capture, detection.bbox, category
                )
            except Exception as exc:  # noqa: BLE001 - классификатор не должен ронять анализ
                warnings.append(
                    f"Классификатор не обработал предмет {hyp_id} "
                    f"({type(exc).__name__})."
                )
                continue
            if guess is None:
                continue
            if guess.category not in CATEGORIES:
                warnings.append(
                    f"Классификатор вернул неизвестную категорию "
                    f"«{guess.category}» для предмета {hyp_id}."
                )
                continue
            if (
                guess.confidence is not None
                and guess.confidence >= self.min_classification_confidence
                and guess.category != category
            ):
                warnings.append(
                    f"Тип предмета {hyp_id} уточнён: {category} → "
                    f"{guess.category} (confidence={guess.confidence})."
                )
                return guess.category
        return category

    def _visual_scores(
        self,
        detections: Mapping[UUID, Detection],
        captures: Mapping[UUID, CaptureImage],
        reference_photos: Sequence[ReferencePhoto],
        index: RegistryIndex,
        warnings: list[str],
    ) -> dict[UUID, float]:
        capture_ids = {detection.capture_id for detection in detections.values()}
        capture_fingerprints: dict[UUID, int | None] = {}
        for capture_id in capture_ids:
            capture = captures.get(capture_id)
            if capture is None or capture.content is None:
                capture_fingerprints[capture_id] = None
                continue
            try:
                capture_fingerprints[capture_id] = self.embedder.fingerprint(
                    capture.content
                )
            except Exception as exc:  # noqa: BLE001 - битое фото не должно ронять анализ
                warnings.append(
                    f"Не удалось сравнить кадр {capture_id} "
                    f"({type(exc).__name__})."
                )
                capture_fingerprints[capture_id] = None

        scores: dict[UUID, float] = {}
        for reference in reference_photos:
            if index.get(reference.asset_id) is None:
                warnings.append(
                    f"Эталонное фото {reference.photo_id} ссылается на ОС вне "
                    "снимка учётного состава."
                )
                continue
            fingerprint: int | None = None
            if reference.content is not None:
                try:
                    fingerprint = self.embedder.fingerprint(reference.content)
                except Exception as exc:  # noqa: BLE001
                    warnings.append(
                        f"Не удалось прочитать эталонное фото "
                        f"{reference.photo_id} ({type(exc).__name__})."
                    )
            for capture_id in capture_ids:
                capture = captures.get(capture_id)
                if capture is None:
                    continue
                if (
                    reference.sha256
                    and capture.sha256
                    and reference.sha256.lower() == capture.sha256.lower()
                ):
                    score = 1.0
                else:
                    capture_fingerprint = capture_fingerprints.get(capture_id)
                    if capture_fingerprint is None or fingerprint is None:
                        continue
                    score = self.embedder.similarity(
                        capture_fingerprint, fingerprint
                    )
                if score > scores.get(reference.asset_id, -1.0):
                    scores[reference.asset_id] = score
        return scores

    def _report_match(
        self,
        hyp_id: UUID,
        observed_code: str | None,
        match: MatchResult,
        index: RegistryIndex,
        warnings: list[str],
    ) -> None:
        if observed_code and match.basis not in (
            "inventory_number",
            "serial_number",
        ):
            warnings.append(
                f"Код «{observed_code}» не найден в реестре; использованы "
                "визуальные или типовые признаки."
            )
        if match.suppressed:
            numbers = ", ".join(
                self._inventory_number(index, candidate.asset_id)
                for candidate in match.suppressed
            )
            warnings.append(
                f"Кандидаты для предмета {hyp_id} уже предложены другому "
                f"предмету и исключены: {numbers}."
            )
        if match.status == "unknown":
            warnings.append(
                f"Для предмета {hyp_id} не найдено кандидатов в реестре."
            )
        if match.status == "ambiguous":
            warnings.append(
                f"Предмет {hyp_id} сопоставлен неоднозначно; требуется выбор "
                "человека."
            )

    def _apply_match(
        self, hypothesis: dict[str, Any], observed_code: str | None, match: MatchResult
    ) -> None:
        hypothesis["candidate_assets"] = [
            {
                "asset_id": str(candidate.asset_id),
                "basis": candidate.basis,
                "score": candidate.score,
            }
            for candidate in match.candidates
        ]
        hypothesis["observed_code"] = observed_code
        hypothesis["recognition_status"] = match.status
        hypothesis["needs_review"] = bool(
            hypothesis.get("needs_review")
        ) or bool(match.needs_review)

    def _inventory_number(self, index: RegistryIndex, asset_id: UUID) -> str:
        asset = index.get(asset_id)
        return asset.inventory_number if asset is not None else str(asset_id)

    def _invalidate_counts(
        self,
        result: dict[str, Any],
        reclassified: set[str],
        warnings: list[str],
    ) -> None:
        counts = result.get("counts")
        if not isinstance(counts, list):
            return
        affected = False
        for count in counts:
            if not isinstance(count, dict):
                continue
            hypothesis_ids = {
                str(value) for value in count.get("hypothesis_ids", [])
            }
            if hypothesis_ids & reclassified:
                count["needs_review"] = True
                affected = True
        if affected:
            warnings.append(
                "Тип предмета уточнён распознаванием; подсчёт по этой "
                "категории требует пересчёта или ручной проверки."
            )

    def _model_versions(self, result: dict[str, Any]) -> dict[str, str]:
        raw = result.get("model_versions", {})
        if not isinstance(raw, Mapping):
            raise RecognitionInputError("model_versions must be an object")
        versions = {str(key): str(value) for key, value in raw.items()}
        versions.update(
            {
                "recognition": f"{self.name}-{self.version}",
                "ocr": f"{self.code_reader.name}-{self.code_reader.version}",
                "classifier": (
                    f"{self.classifier.name}-{self.classifier.version}"
                ),
                "visual": f"{self.embedder.name}-{self.embedder.version}",
            }
        )
        return versions

    def _uuid(self, value: Any, field: str) -> UUID:
        try:
            return UUID(str(value))
        except (TypeError, ValueError) as exc:
            raise RecognitionInputError(
                f"{field} must be a UUID, got {value!r}"
            ) from exc
