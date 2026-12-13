from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from services.api.dependencies import Actor, Assignments
from services.api.schemas import (
    ActivityKind,
    AdminActivity,
    AssetEdit,
    Assignment,
    CreateAssignment,
    Finding,
    History,
    Receipt,
    Registry,
    RegistryAsset,
    Scan,
    ScanReceipt,
    Snapshot,
)

router = APIRouter(prefix="/assignments")
scan_router = APIRouter()
admin_router = APIRouter(prefix="/admin")


@admin_router.get("/registry", operation_id="getRegistry")
def registry(actor: Actor, service: Assignments) -> Registry:
    return service.registry(actor)


@admin_router.post("/registry/{id}", operation_id="editAsset")
def edit_asset(
    id: UUID, body: AssetEdit, actor: Actor, service: Assignments
) -> RegistryAsset:
    return service.edit_asset(actor, id, body)


@scan_router.post("/findings", status_code=201, operation_id="recordFinding")
def record_finding(
    body: Finding, actor: Actor, service: Assignments, response: Response
) -> Receipt:
    receipt, created = service.record_event(actor, body)
    if not created:
        response.status_code = 200
    assert isinstance(receipt, Receipt)
    return receipt


@admin_router.get("/activity", operation_id="listAdminActivity")
def list_admin_activity(
    actor: Actor,
    service: Assignments,
    kind: ActivityKind = "scan",
    q: Annotated[str, Query(max_length=255)] = "",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
) -> AdminActivity:
    return service.activity(actor, kind, q, page)


@scan_router.post("/observations/scans", status_code=201, operation_id="recordScan")
def record_scan(
    body: Scan,
    actor: Actor,
    service: Assignments,
    response: Response,
) -> ScanReceipt:
    receipt, created = service.record_event(actor, body)
    assert isinstance(receipt, ScanReceipt)
    if not created:
        response.status_code = 200
    return receipt


@router.get("", operation_id="listAssignments")
def list_assignments(actor: Actor, service: Assignments) -> list[Assignment]:
    return service.list(actor)


@router.post("", status_code=201, operation_id="createAssignment")
def create_assignment(
    body: CreateAssignment, actor: Actor, service: Assignments
) -> Assignment:
    return service.create(actor, body)


@router.get("/{id}/snapshot", operation_id="getSnapshot")
def get_snapshot(id: UUID, actor: Actor, service: Assignments) -> Snapshot:
    return service.snapshot(actor, id)


@router.get("/{id}/history", operation_id="getHistory")
def get_history(id: UUID, actor: Actor, service: Assignments) -> History:
    return service.history(actor, id)
