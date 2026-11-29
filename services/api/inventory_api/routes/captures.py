from collections.abc import AsyncGenerator, AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from shared.errors import ApiError

from ..dependencies import Actor, Captures
from ..schemas import CaptureReceipt, CaptureUpload
from ..services.captures import MAX_PHOTO_BYTES

router = APIRouter()
MAX_MULTIPART_BYTES = MAX_PHOTO_BYTES + 64 * 1024


class MultipartTooLarge(MultiPartException):
    pass


async def bounded_stream(request: Request) -> AsyncGenerator[bytes, None]:
    received = 0
    try:
        async for chunk in request.stream():
            received += len(chunk)
            if received > MAX_MULTIPART_BYTES:
                raise MultipartTooLarge("Request exceeds the multipart size limit")
            yield chunk
    except ClientDisconnect:
        raise MultiPartException("Upload interrupted") from None


async def capture_form(
    request: Request, _: Actor
) -> AsyncIterator[tuple[CaptureUpload, UploadFile]]:
    content_type = (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
    )
    if content_type != "multipart/form-data":
        raise ApiError(415, "multipart/form-data is required")
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isdecimal() or len(length) > 12:
            raise ApiError(400, "Invalid Content-Length")
        if int(length) > MAX_MULTIPART_BYTES:
            raise ApiError(413, "Upload exceeds 20 MiB")
    parser = MultiPartParser(
        request.headers,
        bounded_stream(request),
        max_files=1,
        max_fields=7,
        max_part_size=8192,
    )
    try:
        form = await parser.parse()
    except MultipartTooLarge:
        raise ApiError(413, "Upload exceeds 20 MiB") from None
    except (MultiPartException, MultipartParseError):
        raise ApiError(400, "Invalid multipart body") from None

    try:
        fields = dict(form)
        if len(fields) != len(form.multi_items()):
            raise ApiError(422, "Duplicate multipart field")
        file = fields.pop("file", None)
        if not isinstance(file, UploadFile):
            raise ApiError(422, "Photo file is required")
        if file.size is not None and file.size > MAX_PHOTO_BYTES:
            raise ApiError(413, "Upload exceeds 20 MiB")
        try:
            body = CaptureUpload.model_validate(fields)
        except ValidationError:
            raise ApiError(422, "Invalid capture metadata") from None
        yield body, file
    finally:
        await form.close()


@router.post("/captures", status_code=201, operation_id="uploadCapture")
def upload_capture(
    upload: Annotated[tuple[CaptureUpload, UploadFile], Depends(capture_form)],
    actor: Actor,
    service: Captures,
    response: Response,
) -> CaptureReceipt:
    body, file = upload
    receipt, created = service.upload(actor, body, file.file, file.content_type)
    if not created:
        response.status_code = 200
    return receipt


@router.get("/photos/{id}", operation_id="getPhoto")
def get_photo(id: UUID, actor: Actor, service: Captures) -> StreamingResponse:
    media_type, data = service.photo(actor, id)
    return StreamingResponse(data, media_type=media_type)
