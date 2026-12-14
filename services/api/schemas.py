import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

Role = Literal["admin", "inspector", "reviewer", "registry_reader", "registry_editor"]
Category = Literal[
    "chair", "table", "monitor", "computer", "projector", "printer", "other"
]
AssignmentStatus = Literal["assigned", "in_progress", "submitted", "reviewed"]
CaptureStatus = Literal["queued", "processing", "completed", "failed"]
CodeType = Literal["qr", "barcode", "datamatrix", "manual"]
MatchStatus = Literal["matched", "unknown", "ambiguous"]
PhotoUniqueness = Literal["unique", "exact_duplicate", "similar"]
ActivityKind = Literal["scan", "photo"]
NonEmpty = Annotated[str, Field(min_length=1)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class Login(DTO):
    username: Annotated[str, Field(min_length=1, max_length=255)]
    password: Annotated[str, Field(min_length=1, max_length=1024)]


class Token(DTO):
    access_token: NonEmpty
    token_type: Literal["bearer"] = "bearer"
    expires_in: Annotated[int, Field(ge=1)]


class User(DTO):
    id: UUID
    username: NonEmpty
    role: Role


class CreateAssignment(DTO):
    campaign_id: UUID
    room_id: UUID
    user_id: UUID


class Assignment(CreateAssignment):
    id: UUID
    room_label: NonEmpty
    status: AssignmentStatus


class Asset(DTO):
    id: UUID
    inventory_number: NonEmpty
    category: Category
    name: NonEmpty
    model: str | None
    serial_number: str | None
    room_id: UUID
    photo_ids: list[UUID]


class Group(DTO):
    id: UUID
    category: Category
    name: NonEmpty
    expected_quantity: Annotated[int, Field(ge=0)]
    unit: NonEmpty
    room_id: UUID


class Challenge(DTO):
    code: NonEmpty
    issued_at_server: datetime
    valid_from: datetime
    valid_until: datetime


class Snapshot(DTO):
    assignment_id: UUID
    snapshot_version: Annotated[int, Field(ge=1)]
    room_id: UUID
    assets: list[Asset]
    low_value_groups: list[Group]
    challenge: Challenge | None


def parse_client_time(value: object) -> object:
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})",
        value,
    ):
        raise ValueError("An ISO 8601 timestamp with timezone is required")
    return value


class CaptureUpload(DTO):
    assignment_id: UUID
    client_capture_id: UUID
    sha256: Sha256
    captured_at_client: (
        Annotated[AwareDatetime, BeforeValidator(parse_client_time)] | None
    ) = None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = (
        None
    )
    accuracy_m: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None

    @model_validator(mode="after")
    def validate_metadata(self) -> "CaptureUpload":
        supplied = self.model_fields_set
        coordinates = {"latitude", "longitude", "accuracy_m"}
        if supplied & coordinates and not coordinates <= supplied:
            raise ValueError(
                "latitude, longitude and accuracy_m must be supplied together"
            )
        if self.captured_at_client is not None:
            try:
                self.captured_at_client = self.captured_at_client.astimezone(UTC)
            except OverflowError:
                raise ValueError(
                    "Client timestamp is outside the supported range"
                ) from None
        return self


class CaptureReceipt(DTO):
    id: UUID
    client_capture_id: UUID
    assignment_id: UUID
    sha256: Sha256
    received_at_server: datetime
    status: CaptureStatus
    phash: Annotated[str, Field(pattern=r"^[0-9a-f]{16}$")] | None = None
    uniqueness: PhotoUniqueness | None = None


class Scan(DTO):
    assignment_id: UUID
    client_event_id: UUID
    created_at_client: (
        Annotated[AwareDatetime, BeforeValidator(parse_client_time)] | None
    )
    capture_id: UUID | None
    code: Annotated[str, Field(min_length=1, max_length=1024, pattern=r"\S")]
    code_type: CodeType


class ScanReceipt(DTO):
    id: UUID
    client_event_id: UUID
    assignment_id: UUID
    created_at_server: datetime
    match_status: MatchStatus
    asset: Asset | None


class AdminScan(DTO):
    kind: Literal["scan"] = "scan"
    code: NonEmpty
    code_type: CodeType
    match_status: MatchStatus
    asset: Asset | None
    capture_id: UUID | None


class AdminPhoto(DTO):
    kind: Literal["photo"] = "photo"
    capture_id: UUID
    sha256: Sha256
    phash: str | None
    uniqueness: PhotoUniqueness | None


class AdminActivityItem(DTO):
    id: UUID
    assignment_id: UUID
    employee: NonEmpty
    room_label: NonEmpty
    received_at_server: datetime
    created_at_client: datetime | None
    details: Annotated[AdminScan | AdminPhoto, Field(discriminator="kind")]


class AdminActivity(DTO):
    scans: int
    matched: int
    photos: int
    page_size: int
    items: list[AdminActivityItem]


class AuditEvent(DTO):
    id: UUID
    event_type: NonEmpty
    actor_id: UUID | None
    created_at_server: datetime
    payload: dict


class History(DTO):
    assignment_id: UUID
    events: list[AuditEvent]


class Health(DTO):
    status: Literal["ok"] = "ok"


class Finding(DTO):
    assignment_id: UUID
    client_event_id: UUID
    created_at_client: (
        Annotated[AwareDatetime, BeforeValidator(parse_client_time)] | None
    )
    capture_id: UUID | None
    asset_id: UUID | None
    kind: Literal["extra", "other_room", "unidentified"]
    comment: str


class Receipt(DTO):
    id: UUID
    client_event_id: UUID
    assignment_id: UUID
    created_at_server: datetime


RegistryText = Annotated[str, Field(pattern=r"\S", max_length=255)]
OptionalText = Annotated[str, Field(max_length=255)] | None


class AssetEdit(DTO):
    inventory_number: RegistryText
    name: RegistryText
    category: Category
    model: OptionalText
    serial_number: OptionalText
    room_id: UUID
    version: Annotated[int, Field(ge=1, strict=True)]


class RegistryAsset(AssetEdit):
    id: UUID


class RegistryRoom(DTO):
    id: UUID
    label: str


class Movement(DTO):
    asset_id: UUID
    from_room_id: UUID
    to_room_id: UUID
    employee: str
    created_at_server: datetime


class Registry(DTO):
    assets: list[RegistryAsset]
    rooms: list[RegistryRoom]
    movements: list[Movement]
