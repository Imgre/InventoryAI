"""Baseline-провайдеры без выбранных весов моделей.

``NullCodeReader`` и ``DetectorCategoryClassifier`` — явные заглушки: они не
угадывают результат. Серверное OCR/VLM подключается отдельной реализацией
протоколов после выбора модели. ``PerceptualHashEmbedder`` — рабочий
dependency-light baseline для сравнения фотографий на Pillow.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from services.api.schemas import Category

from ..codes import code_tokens, display_code
from ..types import BBox, CaptureImage, CategoryGuess, CodeReading


class NullCodeReader:
    """Серверное OCR не подключено: используем только клиентские сканы."""

    name = "ocr-not-configured"
    version = "0"

    def read(self, capture: CaptureImage) -> Sequence[CodeReading]:
        return ()


class OcrCodeReader:
    """Адаптер под выбранный OCR-движок.

    ``extract_text`` получает байты JPEG/PNG и возвращает сырой текст.
    Адаптер не привязан к Tesseract/PaddleOCR и не тянет системные бинарники.
    """

    def __init__(
        self,
        extract_text: Callable[[bytes], str],
        *,
        name: str = "ocr",
        version: str = "baseline-1",
        confidence: float = 0.6,
    ) -> None:
        if not 0 <= confidence <= 1:
            raise ValueError("confidence must be in 0..1")
        self._extract_text = extract_text
        self.name = name
        self.version = version
        self.confidence = confidence

    def read(self, capture: CaptureImage) -> Sequence[CodeReading]:
        if capture.content is None:
            return ()
        text = self._extract_text(capture.content)
        return tuple(
            CodeReading(
                capture_id=capture.capture_id,
                code=display_code(token),
                code_type="ocr",
                confidence=self.confidence,
                bbox=None,
            )
            for token in code_tokens(text)
        )


class DetectorCategoryClassifier:
    """Тип предмета берётся из детекции; VLM пока не подключена."""

    name = "detector-category"
    version = "1"

    def classify(
        self, capture: CaptureImage, bbox: BBox, fallback: Category
    ) -> CategoryGuess | None:
        return CategoryGuess(category=fallback, confidence=None)


class PerceptualHashEmbedder:
    """dHash 64 бита: устойчив к масштабу, яркости и перекодированию.

    Ищет визуально похожие кадры, но не доказывает тождество экземпляра.
    Одинаковый байтовый SHA-256 обрабатывается вызывающим кодом отдельно.
    """

    name = "dhash"
    version = "1"

    def __init__(self, size: int = 8) -> None:
        if size < 2:
            raise ValueError("size must be at least 2")
        self.size = size
        self.bits = size * size

    def fingerprint(self, content: bytes) -> int:
        try:
            with Image.open(BytesIO(content)) as image:
                grayscale = image.convert("L").resize(
                    (self.size + 1, self.size), Image.Resampling.LANCZOS
                )
                pixels = list(grayscale.tobytes())
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ValueError("image cannot be fingerprinted") from exc

        value = 0
        row = self.size + 1
        for y in range(self.size):
            for x in range(self.size):
                left = pixels[y * row + x]
                right = pixels[y * row + x + 1]
                value = (value << 1) | int(left > right)
        return value

    def similarity(self, left: int, right: int) -> float:
        return 1.0 - ((left ^ right).bit_count() / self.bits)
