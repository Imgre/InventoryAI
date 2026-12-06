from hashlib import sha256
from hmac import compare_digest
from typing import BinaryIO
from uuid import UUID

from PIL import Image
from sqlalchemy.exc import IntegrityError

from services.api.models import Capture
from services.api.schemas import CaptureReceipt, CaptureUpload, User
from services.api.uow import UoWFactory
from services.assignment_service.src.service.assignment_service import (
    require_assignment,
)
from shared.errors import ApiError
from shared.storage import IMAGE_TYPES, PhotoStorage

from .photo_hash import SIMILAR_DISTANCE, perceptual_hash

MAX_PHOTO_BYTES = 20 * 1024 * 1024


def check_image(
    file: BinaryIO,
    expected_sha256: str,
    content_type: str | None,
) -> tuple[str, str]:
    if content_type is None or content_type not in IMAGE_TYPES.values():
        raise ApiError(415, "Выберите фотографию в формате JPEG или PNG.")
    checksum = sha256()
    while chunk := file.read(1024 * 1024):
        checksum.update(chunk)
    if not compare_digest(checksum.hexdigest(), expected_sha256):
        raise ApiError(
            422, "Контрольная сумма фотографии не совпала. Отправьте файл повторно."
        )
    try:
        file.seek(0)
        with Image.open(file, formats=list(IMAGE_TYPES)) as image:
            if IMAGE_TYPES.get(image.format or "") != content_type:
                raise ApiError(
                    415, "Формат изображения отличается от указанного при загрузке."
                )
            if image.width * image.height > 32_000_000:
                raise ApiError(413, "Разрешение фотографии превышает 32 мегапикселя.")
            image.verify()
        file.seek(0)
        with Image.open(file, formats=list(IMAGE_TYPES)) as image:
            image.load()
            phash = perceptual_hash(image)
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
        raise ApiError(
            415, "Не удалось открыть изображение. Выберите файл JPEG или PNG."
        ) from None
    file.seek(0)
    return content_type, phash


def replay(capture: Capture, body: CaptureUpload) -> tuple[CaptureReceipt, bool]:
    if any(
        getattr(capture, name) != value for name, value in body.model_dump().items()
    ):
        raise ApiError(
            409, "Фотография с этим идентификатором уже отправлена с другими данными."
        )
    return CaptureReceipt.model_validate(capture), False


class CaptureService:
    def __init__(self, uow: UoWFactory, storage: PhotoStorage):
        self.uow = uow
        self.storage = storage

    def upload(
        self, actor: User, body: CaptureUpload, file: BinaryIO, content_type: str | None
    ) -> tuple[CaptureReceipt, bool]:
        if actor.role != "inspector":
            raise ApiError(403, "Загружать фотографии может только инспектор.")
        with self.uow() as uow:
            require_assignment(uow, actor, body.assignment_id)
        content_type, phash = check_image(file, body.sha256, content_type)
        try:
            with self.uow() as uow:
                assignment = require_assignment(
                    uow, actor, body.assignment_id, lock=True
                )
                existing = uow.captures.by_client_id(actor.id, body.client_capture_id)
                if existing is not None:
                    return replay(existing, body)
                if assignment.status not in ("assigned", "in_progress"):
                    raise ApiError(409, "Задание уже передано на сверку.")

                previous = uow.captures.hashes(assignment.id)
                uniqueness = "unique"
                if any(sha == body.sha256 for sha, _ in previous):
                    uniqueness = "exact_duplicate"
                elif any(
                    old is not None
                    and (int(old, 16) ^ int(phash, 16)).bit_count() <= SIMILAR_DISTANCE
                    for _, old in previous
                ):
                    uniqueness = "similar"
                capture = Capture(
                    **body.model_dump(),
                    user_id=actor.id,
                    storage_key=f"captures/{actor.id}/{body.client_capture_id}/{body.sha256}",
                    phash=phash,
                    uniqueness=uniqueness,
                    status="completed",
                )
                uow.captures.add(capture)
                self.storage.put(capture.storage_key, file, content_type)
                assignment.status = "in_progress"
                uow.assignments.audit(
                    assignment.id,
                    actor.id,
                    "capture_uploaded",
                    {
                        "capture_id": str(capture.id),
                        **body.model_dump(mode="json"),
                        "phash": phash,
                        "uniqueness": uniqueness,
                    },
                )
                result = CaptureReceipt.model_validate(capture)
                uow.commit()
                return result, True
        except IntegrityError:
            with self.uow() as uow:
                existing = uow.captures.by_client_id(actor.id, body.client_capture_id)
                if existing is None:
                    raise
                return replay(existing, body)

    def photo(self, actor: User, id: UUID):
        with self.uow() as uow:
            if capture := uow.captures.get(id):
                require_assignment(uow, actor, capture.assignment_id)
                key = capture.storage_key
            elif photo := uow.registry.photo(id):
                if not uow.assignments.allows_reference_photo(
                    actor, photo.asset_id, photo.id
                ):
                    raise ApiError(403, "У вас нет доступа к этой фотографии.")
                key = photo.storage_key
            else:
                raise ApiError(404, "Фотография не найдена.")
        return self.storage.read(key)
