"""Общие фикстуры unit-тестов модуля распознавания."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest

from services.recognition.src.types import RegistryAsset


@dataclass(frozen=True)
class Ids:
    run: UUID
    assignment: UUID
    capture_1: UUID
    capture_2: UUID
    detection_1: UUID
    detection_2: UUID
    hypothesis_1: UUID
    hypothesis_2: UUID
    asset_a: UUID
    asset_b: UUID
    asset_c: UUID
    room: UUID


@pytest.fixture
def ids() -> Ids:
    return Ids(
        run=UUID("00000000-0000-4000-8000-000000000001"),
        assignment=UUID("00000000-0000-4000-8000-000000000002"),
        capture_1=UUID("00000000-0000-4000-8000-000000000003"),
        capture_2=UUID("00000000-0000-4000-8000-000000000004"),
        detection_1=UUID("00000000-0000-4000-8000-000000000005"),
        detection_2=UUID("00000000-0000-4000-8000-000000000006"),
        hypothesis_1=UUID("00000000-0000-4000-8000-000000000007"),
        hypothesis_2=UUID("00000000-0000-4000-8000-000000000008"),
        asset_a=UUID("00000000-0000-4000-8000-000000000010"),
        asset_b=UUID("00000000-0000-4000-8000-000000000011"),
        asset_c=UUID("00000000-0000-4000-8000-000000000012"),
        room=UUID("00000000-0000-4000-8000-000000000020"),
    )


def bbox(x: float = 0.1, y: float = 0.1) -> dict[str, float]:
    return {"x": x, "y": y, "width": 0.2, "height": 0.2}


def detection(
    detection_id: UUID,
    capture_id: UUID,
    category: str = "monitor",
    *,
    x: float = 0.1,
    confidence: float | None = 0.9,
) -> dict[str, Any]:
    return {
        "detection_id": str(detection_id),
        "capture_id": str(capture_id),
        "category": category,
        "bbox": bbox(x),
        "confidence": confidence,
    }


def hypothesis(
    hypothesis_id: UUID,
    detection_ids: list[UUID],
    category: str = "monitor",
    *,
    needs_review: bool = True,
) -> dict[str, Any]:
    return {
        "hypothesis_id": str(hypothesis_id),
        "detection_ids": [str(value) for value in detection_ids],
        "category": category,
        "recognition_status": "unknown",
        "candidate_assets": [],
        "observed_code": None,
        "needs_review": needs_review,
        "defects": [],
    }


@pytest.fixture
def make_draft(ids: Ids):
    def build(
        *,
        detections: list[dict[str, Any]] | None = None,
        hypotheses: list[dict[str, Any]] | None = None,
        counts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        detections = detections if detections is not None else [
            detection(ids.detection_1, ids.capture_1),
            detection(ids.detection_2, ids.capture_2, x=0.6),
        ]
        hypotheses = hypotheses if hypotheses is not None else [
            hypothesis(ids.hypothesis_1, [ids.detection_1]),
            hypothesis(ids.hypothesis_2, [ids.detection_2]),
        ]
        return {
            "schema_version": "1.0.0",
            "analysis_run_id": str(ids.run),
            "assignment_id": str(ids.assignment),
            "model_versions": {"detector": "test-1"},
            "capture_ids": [str(ids.capture_1), str(ids.capture_2)],
            "detections": detections,
            "hypotheses": hypotheses,
            "counts": counts if counts is not None else [],
            "photo_verifications": [],
            "warnings": [],
            "created_at_server": "2026-11-30T10:00:00Z",
        }

    return build


@pytest.fixture
def registry(ids: Ids) -> list[RegistryAsset]:
    return [
        RegistryAsset(
            id=ids.asset_a,
            inventory_number="INV-MON-001",
            category="monitor",
            name="Монитор Dell U2419H",
            model="Dell U2419H",
            serial_number="SN-DELL-77",
            room_id=ids.room,
        ),
        RegistryAsset(
            id=ids.asset_b,
            inventory_number="INV-MON-002",
            category="monitor",
            name="Монитор Dell U2419H",
            model="Dell U2419H",
            room_id=ids.room,
        ),
        RegistryAsset(
            id=ids.asset_c,
            inventory_number="INV-MON-003",
            category="monitor",
            name="Монитор Dell U2419H",
            model="Dell U2419H",
            room_id=ids.room,
        ),
    ]
