"""Демонстрация модуля распознавания на детерминированном сценарии.

Запуск из корня репозитория::

    python -m services.recognition.demo
    python -m services.recognition.demo --output .local/ai-result.json

Сценарий не содержит реальных персональных данных и не требует модельных
весов: коды приходят из клиентского скана, тип — из детекции CV.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from .src.service.recognition_service import RecognitionService
from .src.service.result import validate_result
from .src.types import CaptureImage, ReferencePhoto, RegistryAsset, ScanObservation


def utc_z() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_draft(scenario: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "analysis_run_id": scenario["analysis_run_id"],
        "assignment_id": scenario["assignment_id"],
        "model_versions": {},
        "capture_ids": [
            item["capture_id"] for item in scenario.get("captures", [])
        ],
        "detections": scenario["detections"],
        "hypotheses": scenario["hypotheses"],
        "counts": scenario.get("counts", []),
        "photo_verifications": scenario.get("photo_verifications", []),
        "warnings": [],
        "created_at_server": scenario.get("created_at_server") or utc_z(),
    }


def build_result(scenario: dict[str, Any]) -> dict[str, Any]:
    service = RecognitionService()
    registry = [
        RegistryAsset(
            id=UUID(str(item["id"])),
            inventory_number=item["inventory_number"],
            category=item["category"],
            name=item["name"],
            model=item.get("model"),
            serial_number=item.get("serial_number"),
            room_id=UUID(str(item["room_id"])) if item.get("room_id") else None,
        )
        for item in scenario.get("registry", [])
    ]
    captures = [
        CaptureImage(
            capture_id=UUID(str(item["capture_id"])),
            sha256=item.get("sha256", ""),
        )
        for item in scenario.get("captures", [])
    ]
    reference_photos = [
        ReferencePhoto(
            photo_id=UUID(str(item["photo_id"])),
            asset_id=UUID(str(item["asset_id"])),
            sha256=item.get("sha256", ""),
        )
        for item in scenario.get("reference_photos", [])
    ]
    scans = [
        ScanObservation(
            code=item["code"],
            code_type=item.get("code_type", "manual"),
            capture_id=(
                UUID(str(item["capture_id"]))
                if item.get("capture_id")
                else None
            ),
        )
        for item in scenario.get("scans", [])
    ]
    return service.enrich(
        build_draft(scenario),
        registry=registry,
        captures=captures,
        reference_photos=reference_photos,
        scans=scans,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Запустить демонстрационное распознавание InventoryAI."
    )
    parser.add_argument(
        "--scenario",
        type=Path,
        default=Path(__file__).with_name("examples") / "scenario.json",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    scenario = json.loads(args.scenario.read_text(encoding="utf-8"))
    result = build_result(scenario)
    validate_result(result)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
        print(f"AI result written to {args.output}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
