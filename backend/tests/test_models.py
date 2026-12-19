"""Tests for /api/models and manual model override."""

import subprocess

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import agent
from app import main as main_mod


def test_parse_agy_models_output_dedupes_and_skips_noise():
    raw = (
        "header line without tab\n"
        "gemini-2.5-pro\tGemini 2.5 Pro\n"
        "gemini-2.5-pro\tDuplicate\n"
        "claude-sonnet-4\t\n"
    )
    assert agent._parse_agy_models_output(raw) == [
        {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro"},
        {"id": "claude-sonnet-4", "label": "claude-sonnet-4"},
    ]


def test_list_agy_models_uses_cli_output(monkeypatch):
    agent._agy_models_cache = None
    monkeypatch.setattr(agent.shutil, "which", lambda _name: "agy")
    monkeypatch.setattr(
        agent.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            ["agy", "models"], 0, stdout="model-a\tModel A\nmodel-b\tModel B\n", stderr=""
        ),
    )
    assert agent.list_agy_models() == [
        {"id": "model-a", "label": "Model A"},
        {"id": "model-b", "label": "Model B"},
    ]
    agent._agy_models_cache = None


def test_chat_request_validates_model_name():
    req = main_mod.ChatRequest(
        messages=[{"role": "user", "content": "hi"}],
        model="  gemini-2.5-pro  ",
    )
    assert req.model == "gemini-2.5-pro"

    with pytest.raises(ValidationError):
        main_mod.ChatRequest(
            messages=[{"role": "user", "content": "hi"}],
            model="--flag injection",
        )


def test_plan_cli_attempts_applies_override_to_primary_only(monkeypatch):
    monkeypatch.setattr(agent.shutil, "which", lambda name: name)
    attempts, _ = agent._plan_cli_attempts("hello", "auto", "full", model_override="custom-model")
    assert attempts[0]["model"] == "custom-model"
    assert attempts[0]["route_reason"] == "Manual"


def test_models_endpoint(monkeypatch):
    monkeypatch.setattr(main_mod.settings, "cli_provider", "agy")
    monkeypatch.setattr(
        main_mod, "list_agy_models", lambda: [{"id": "model-a", "label": "Model A"}]
    )
    res = TestClient(main_mod.app).get("/api/models")
    assert res.status_code == 200
    assert res.json()["models"] == [{"id": "model-a", "label": "Model A"}]
