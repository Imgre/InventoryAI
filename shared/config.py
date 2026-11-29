import os
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import URL


def database_url() -> str | URL:
    if url := os.environ.get("INVENTORY_DATABASE_URL"):
        return url
    return URL.create(
        "postgresql+psycopg",
        username="inventory",
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ.get("INVENTORY_DATABASE_HOST", "127.0.0.1"),
        database="inventory",
    )


@dataclass(frozen=True)
class Settings:
    database_url: str | URL = field(repr=False)
    jwt_private_key_file: Path
    s3_endpoint: str
    s3_access_key: str = field(repr=False)
    s3_secret_key: str = field(repr=False)
    s3_bucket: str = "inventory-photos"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=database_url(),
            jwt_private_key_file=Path(os.environ["INVENTORY_JWT_PRIVATE_KEY_FILE"]),
            s3_endpoint=os.environ["INVENTORY_S3_ENDPOINT"],
            s3_access_key=os.environ["AWS_ACCESS_KEY_ID"],
            s3_secret_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        )
