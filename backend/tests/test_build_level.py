"""The character level the AI is told: the build's own, never an older one from the game log."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from app import agent
from app.config import Settings


async def _collect_chat(**kwargs):
    async for _ in agent.stream_poe2_chat(
        history=[{"role": "user", "content": "Check my level"}],
        **kwargs,
    ):
        pass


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


def test_tags_level_fallback_and_chat_build_metadata_inheritance():
    from app.main import _chat_build_with_snapshot

    stored = {
        "url": "pob2-local://Build",
        "title": "Witchhunter Crossbow Shot (Lv 92)",
        "level": "92",
        "class_name": "Mercenary",
        "ascendancy": "Witchhunter",
        "local_file": "CurrentBuild.xml",
    }
    client_payload = {"url": "pob2-local://Build", "title": "Witchhunter Crossbow Shot (Lv 92)"}
    merged = _chat_build_with_snapshot(client_payload, {"loaded_build": stored})
    assert merged["level"] == "92"
    assert merged["class_name"] == "Mercenary"
    assert merged["ascendancy"] == "Witchhunter"

    captured_prompts: list[str] = []

    async def fake_cli_turn(**kwargs):
        captured_prompts.append(kwargs["prompt"])
        yield {"type": "_turn_result", "conversation_id": "", "response": "ok", "streamed_any_delta": False}

    settings = Settings(_env_file=None, cli_provider="agy")
    with (
        patch("app.agent.get_settings", return_value=settings),
        patch("app.agent.shutil.which", return_value="/bin/agy"),
        patch("app.agent._run_cli_turn", side_effect=fake_cli_turn),
    ):
        asyncio.run(
            _collect_chat(
                loaded_build={"title": "Witchhunter", "tags": ["Mercenary", "Lv 92"]},
                game_state={"zone": "Shoreline Hideout", "area_level": 65, "character_level": 89},
            )
        )
    assert '"character_level": 89' not in captured_prompts[-1]
    assert "Lv 92 (authoritative)" in captured_prompts[-1]
