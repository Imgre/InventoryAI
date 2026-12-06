from uuid import UUID

from fastapi import APIRouter, Response

from services.api.dependencies import Actor, Assignments
from services.api.schemas import (
    Assignment,
    CreateAssignment,
    History,
    Scan,
    ScanReceipt,
    Snapshot,
)

router = APIRouter(prefix="/assignments")
scan_router = APIRouter()


@scan_router.post("/observations/scans", status_code=201, operation_id="recordScan")
def record_scan(
    body: Scan,
    actor: Actor,
    service: Assignments,
    response: Response,
) -> ScanReceipt:
    receipt, created = service.record_scan(actor, body)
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
