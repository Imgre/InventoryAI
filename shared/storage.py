from collections.abc import Iterator
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .config import Settings
from .errors import ApiError

IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png"}


class PhotoStorage:
    def __init__(self, settings: Settings):
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name="us-east-1",
            config=Config(
                connect_timeout=3,
                read_timeout=10,
                retries={"total_max_attempts": 2, "mode": "standard"},
                request_checksum_calculation="when_required",
                s3={"addressing_style": "path"},
            ),
        )

    def put(self, key: str, data: BinaryIO, content_type: str) -> None:
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            )
        except (BotoCoreError, ClientError) as exc:
            raise ApiError(503, "Photo storage is unavailable") from exc

    def read(self, key: str) -> tuple[str, Iterator[bytes]]:
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise ApiError(503, "Photo storage is unavailable") from exc
        body = obj["Body"]
        media_type = obj.get("ContentType")
        if media_type not in IMAGE_TYPES.values():
            body.close()
            raise ApiError(503, "Stored photo has an invalid content type")

        def chunks() -> Iterator[bytes]:
            try:
                yield from body.iter_chunks(64 * 1024)
            finally:
                body.close()

        return media_type, chunks()
