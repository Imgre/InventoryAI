"""Демо-сценарий и проверка контракта для модуля распознавания."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from services.recognition.demo import build_result
from services.recognition.src.service.result import (
    RecognitionResultError,
    validate_result,
)

SCENARIO = (
    Path(__file__).resolve().parents[2]
    / "services"
    / "recognition"
    / "examples"
    / "scenario.json"
)


def load_scenario() -> dict:
    return json.loads(SCENARIO.read_text(encoding="utf-8"))


def test_demo_scenario_produces_valid_proposals():
    result = build_result(load_scenario())
    validate_result(result)
    first, second = result["hypotheses"]
    assert first["recognition_status"] == "suggested"
    assert first["observed_code"] == "INV-MON-001"
    assert first["candidate_assets"][0]["basis"] == "inventory_number"
    assert second["recognition_status"] == "ambiguous"
    assert len(second["candidate_assets"]) == 2
    assert result["model_versions"]["recognition"] == "recognition-1.0.0"


def test_ai_cannot_assert_human_confirmation():
    result = build_result(load_scenario())
    result["hypotheses"][0]["recognition_status"] = "confirmed"
    with pytest.raises(RecognitionResultError):
        validate_result(result)
