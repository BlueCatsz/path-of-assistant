"""Tests for active model tier metadata and stale Client.txt level suppression."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import agent, app_settings
from app.config import Settings


def test_settings_endpoint_reports_local_and_cloud_tiers(monkeypatch):
    app = FastAPI()
    app.include_router(app_settings.router)
    client = TestClient(app)

    local_cfg = Settings(
        _env_file=None,
        cli_provider="ollama",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_auto_model="qwen2.5-coder:14b",
        context_profile="compact",
    )
    monkeypatch.setattr(app_settings, "get_settings", lambda: local_cfg)
    monkeypatch.setattr(app_settings.shutil, "which", lambda name: name)
    cli_local = client.get("/api/settings").json()["cli"]
    assert cli_local["tier"] == "local"
    assert cli_local["active_models"]["auto"] == "qwen2.5-coder:14b"
    assert cli_local["base_url"] == "http://127.0.0.1:11434/v1"
    assert cli_local["context_profile"] == "compact"

    cloud_cfg = Settings(_env_file=None, cli_provider="agy")
    monkeypatch.setattr(app_settings, "get_settings", lambda: cloud_cfg)
    cli_cloud = client.get("/api/settings").json()["cli"]
    assert cli_cloud["tier"] == "cloud_cli"
    assert cli_cloud["base_url"] == ""
    assert cli_cloud["active_models"]["auto"] == cloud_cfg.agy_auto_model


def test_stale_client_txt_level_below_pob2_build_is_omitted():
    captured_prompts: list[str] = []

    async def fake_cli_turn(**kwargs):
        captured_prompts.append(kwargs["prompt"])
        yield {"type": "_turn_result", "conversation_id": "", "response": "ok", "streamed_any_delta": False}

    settings = Settings(_env_file=None, cli_provider="agy")

    async def run_with_level(log_level: int) -> str:
        captured_prompts.clear()
        with (
            patch("app.agent.get_settings", return_value=settings),
            patch("app.agent.shutil.which", return_value="/bin/agy"),
            patch("app.agent._run_cli_turn", side_effect=fake_cli_turn),
        ):
            async for _ in agent.stream_poe2_chat(
                history=[{"role": "user", "content": "Check my level"}],
                loaded_build={"title": "Main", "level": 92},
                game_state={"zone": "Shoreline Hideout", "area_level": 65, "character_level": log_level},
            ):
                pass
        return captured_prompts[-1]

    stale = asyncio.run(run_with_level(89))
    assert "Shoreline Hideout" in stale
    assert '"character_level": 89' not in stale

    newer = asyncio.run(run_with_level(93))
    assert '"character_level": 93' in newer
