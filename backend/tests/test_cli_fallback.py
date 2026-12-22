from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

import app.agent as agent
from app.config import Settings

QUOTA_MSG = (
    "Individual quota reached. Please upgrade your subscription to increase your limits. "
    "Resets in 62h52m14s."
)


def _settings(**overrides) -> Settings:
    base = {"cli_provider": "agy", "cli_fallback_provider": "claude"}
    base.update(overrides)
    return Settings(_env_file=None, **base)


@pytest.fixture(autouse=True)
def _clean_cooldowns():
    agent._quota_cooldowns.clear()
    yield
    agent._quota_cooldowns.clear()


def _run_chat(settings: Settings, script: dict, calls: list, which=None, mode: str = "auto") -> list[dict]:
    """Drive stream_poe2_chat with fake CLIs. ``script[provider]`` is a list of events to emit."""

    async def fake_cli_turn(**kwargs):
        calls.append((kwargs["provider"], kwargs["model"]))
        for ev in script[kwargs["provider"]]:
            yield ev

    async def _go() -> list[dict]:
        out = []
        with (
            patch("app.agent.get_settings", return_value=settings),
            patch("app.agent.shutil.which", side_effect=which or (lambda b: f"/bin/{b}")),
            patch("app.agent._run_cli_turn", side_effect=fake_cli_turn),
        ):
            async for ev in agent.stream_poe2_chat(
                history=[{"role": "user", "content": "Is Lightning Arrow good?"}], mode=mode
            ):
                out.append(ev)
        return out

    return asyncio.run(_go())


CLAUDE_OK = [
    {"type": "token", "text": "Yes, "},
    {"type": "token", "text": "it is."},
    {"type": "_turn_result", "conversation_id": "c-1", "response": "Yes, it is.", "streamed_any_delta": True},
]
AGY_QUOTA = [{"type": "_turn_error", "message": QUOTA_MSG, "streamed_any_delta": False}]


def test_agy_quota_falls_back_to_claude_and_then_skips_agy():
    calls: list = []
    s = _settings()
    events = _run_chat(s, {"agy": AGY_QUOTA, "claude": CLAUDE_OK}, calls)
    assert [c[0] for c in calls] == ["agy", "claude"]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Yes, it is."
    assert any(e["type"] == "status" and "agy quota reached" in e["label"] for e in events)
    assert events[-1]["type"] == "done"
    assert not any(e["type"] == "error" for e in events)
    # Fallback announces its own model in the UI
    metas = [e for e in events if e["type"] == "meta"]
    assert metas[-1]["model"] == s.claude_auto_model and "fallback" in metas[-1]["route_reason"]

    # Next message: agy's model is cooling down until its quota resets, so claude answers directly
    calls.clear()
    events = _run_chat(s, {"agy": AGY_QUOTA, "claude": CLAUDE_OK}, calls)
    assert [c[0] for c in calls] == ["claude"]
    assert any(e["type"] == "status" and "resets in 62h52m" in e["label"] for e in events)


def test_cooldown_is_per_model_so_other_agy_models_keep_working():
    calls: list = []
    s = _settings()
    _run_chat(s, {"agy": AGY_QUOTA, "claude": CLAUDE_OK}, calls)  # auto model hits quota
    calls.clear()
    agy_ok = [{"type": "_turn_result", "conversation_id": "a-1", "response": "ok", "streamed_any_delta": False}]
    _run_chat(s, {"agy": agy_ok, "claude": CLAUDE_OK}, calls, mode="fast")
    assert calls == [("agy", s.agy_fast_model)]


def test_no_fallback_after_the_main_cli_already_streamed_text():
    calls: list = []
    partial = [
        {"type": "token", "text": "Half an answer"},
        {"type": "_turn_error", "message": "connection reset", "streamed_any_delta": True},
    ]
    events = _run_chat(_settings(), {"agy": partial, "claude": CLAUDE_OK}, calls)
    assert [c[0] for c in calls] == ["agy"]
    assert events[-1] == {"type": "error", "message": "connection reset"}


def test_without_fallback_the_error_is_shown_as_before():
    calls: list = []
    events = _run_chat(_settings(cli_fallback_provider=""), {"agy": AGY_QUOTA}, calls)
    assert [c[0] for c in calls] == ["agy"]
    assert events[-1] == {"type": "error", "message": QUOTA_MSG}


def test_missing_main_cli_binary_uses_the_fallback():
    calls: list = []
    events = _run_chat(
        _settings(), {"claude": CLAUDE_OK}, calls,
        which=lambda b: None if b == "agy" else f"/bin/{b}",
    )
    assert [c[0] for c in calls] == ["claude"]
    assert any(e["type"] == "status" and "`agy` CLI not found" in e["label"] for e in events)
    assert events[-1]["type"] == "done"


def test_quota_detection_and_reset_parsing():
    assert agent._is_quota_error(QUOTA_MSG)
    assert agent._is_quota_error("RESOURCE_EXHAUSTED (code 429)")
    assert agent._is_quota_error("You've hit your usage limit")
    assert not agent._is_quota_error("connection reset")
    assert agent._quota_cooldown_seconds(QUOTA_MSG) == 62 * 3600 + 52 * 60 + 14
    assert agent._quota_cooldown_seconds("Resets in 45m") == 45 * 60
    assert agent._quota_cooldown_seconds("quota reached") == agent.DEFAULT_QUOTA_COOLDOWN_S
    assert agent._quota_cooldown_seconds("Resets in 900h") == agent.MAX_QUOTA_COOLDOWN_S


def test_fallback_setting_ignores_same_or_unknown_provider():
    assert _settings().fallback_cli_provider() == "claude"
    assert _settings(cli_fallback_provider="agy").fallback_cli_provider() is None
    assert _settings(cli_fallback_provider="nope").fallback_cli_provider() is None
    assert _settings(cli_fallback_provider=" Claude ").fallback_cli_provider() == "claude"


def test_prompt_uses_each_clis_own_tool_names():
    claude = agent._build_system_prompt("wiki_only", "claude")
    assert "`Bash`" in claude and "`WebSearch`" in claude and "`WebFetch`" in claude
    assert "run_command" not in claude and "search_web" not in claude
    agy = agent._build_system_prompt("wiki_only", "agy")
    assert "`run_command`" in agy and "`search_web`" in agy and "`read_url_content`" in agy
    assert "{" not in agent._build_system_prompt("wiki_only", "goose").split("poe2_tool.py")[0][-5:]


def test_turkish_message_gets_explicit_turkish_reply_instruction():
    for text in ("güç sınavı diye bi şey açıldı o ne", "bu ne ne secicem", "Lightning Arrow mi iyi bi de ne alayim"):
        assert agent._looks_turkish(text), text
    for text in ("What does Lightning Arrow do?", "Is this bow an upgrade for my build?"):
        assert not agent._looks_turkish(text), text

    fresh = agent._build_fresh_prompt(
        [{"role": "user", "content": "güç sınavı diye bi şey açıldı o ne"}], "wiki_only", provider="claude"
    )
    assert fresh.rstrip().endswith(
        "Keep official PoE 2 item, skill, ascendancy, passive node and league names in English."
    )
    assert "Write your entire answer in Turkish" in fresh
    resumed = agent._build_resumed_prompt("bu silah iyi mi", context_changed=False)
    assert "Write your entire answer in Turkish" in resumed.split("bu silah iyi mi")[-1]
    english = agent._build_fresh_prompt([{"role": "user", "content": "What is Lightning Arrow?"}], "wiki_only")
    assert "Turkish." not in english.split("LATEST USER MESSAGE")[-1]


def test_spanish_message_gets_explicit_spanish_reply_instruction():
    for text in ("¿cómo mejoro mi armadura con esta arma?", "no sé qué pasiva tomar, gracias", "¿Qué casco me conviene para mi build?"):
        assert agent._looks_spanish(text), text
    for text in ("What does Lightning Arrow do?", "Is this bow an upgrade for my build?", "bu build icin ne alayim"):
        assert not agent._looks_spanish(text), text

    fresh = agent._build_fresh_prompt(
        [{"role": "user", "content": "¿cómo mejoro mi armadura con esta arma?"}], "wiki_only", provider="claude"
    )
    assert "Write your entire answer in Spanish" in fresh
    # A single English loanword accent is not Spanish ('café', 'résumé')
    assert not agent._looks_spanish("is the café item good for my build?")
    # Unaccented 'item' in English or Turkish must not count as a Spanish word
    assert not agent._looks_spanish("check this item for vida")
    assert not agent._looks_spanish("bu item iyi mi, arco gibi")
    assert agent._looks_spanish("este ítem tiene buena vida")
    # Turkish still wins its own directive when the message is Turkish
    assert not agent._looks_spanish("bu yay iyi mi, ne alayım")
    assert "Turkish" in agent._language_directive("bu yay iyi mi, ne alayım")
    assert "Spanish" in agent._language_directive("¿cómo mejoro mi armadura con esta arma?")


def test_language_directive_chinese_and_not_japanese():
    assert agent._looks_chinese("這個頭盔適合我的流派嗎？") is True
    assert agent._looks_chinese("这个头盔适合我的流派吗？") is True
    assert agent._looks_chinese("このヘルメットは強いですか？") is False
    assert agent._looks_chinese("is this helmet good?") is False
    directive = agent._language_directive("這個頭盔適合我的流派嗎？")
    assert "Chinese" in directive
    assert "official PoE 2" in directive


def test_language_directive_japanese_french_and_portuguese():
    assert agent._looks_japanese("このヘルメットは強いですか？") is True
    assert "Japanese" in agent._language_directive("このヘルメットは強いですか？")

    assert agent._looks_french("Bonjour, quel casque est meilleur pour mon build ?") is True
    assert agent._looks_french("Is this helmet good for my build?") is False
    assert "French" in agent._language_directive("Comment améliorer mon armure et mes dégâts ?")

    assert agent._looks_portuguese("Como melhorar a evasão e vida da minha build?") is True
    assert agent._looks_portuguese("Qual o melhor elmo para minha build?") is True
    assert agent._looks_portuguese("Is this helmet good for my build?") is False
    assert "Portuguese" in agent._language_directive("Como melhorar a evasão e vida da minha build?")
    assert "Portuguese" in agent._language_directive("Qual o melhor elmo para minha build?")
    # Spanish still routes to Spanish, Turkish still routes to Turkish
    assert "Spanish" in agent._language_directive("¿cómo mejoro mi armadura con esta arma?")
    assert "Turkish" in agent._language_directive("güç sınavı diye bi şey açıldı o ne")


def test_language_directive_korean():
    question = "이 투구가 내 빌드에 좋아?"
    assert "Write your entire answer in Korean" in agent._language_directive(question)
    assert "official PoE 2" in agent._language_directive(question)
    assert "Korean" in agent._language_directive("ㅇㅇ")  # chat shorthand is typed in single letters
    # A Chinese character inside Korean text does not make it Chinese
    assert "Korean" in agent._language_directive("이 활의 物理 피해는?")
    for other, text in (
        ("Japanese", "このヘルメットは強いですか？"),
        ("Chinese", "這個頭盔適合我的流派嗎？"),
        ("Turkish", "bu yay iyi mi, ne alayım"),
    ):
        assert other in agent._language_directive(text)
    assert "Korean" not in agent._language_directive("Is this helmet good for my build?")


def test_korean_item_under_another_language_follows_the_rule_of_the_other_scripts():
    """The directive reads the whole message, item included, exactly as for Japanese and Chinese copies."""
    for language, item in (
        ("Japanese", "アイテムクラス：指輪\nレアリティ：レア"),
        ("Chinese", "物品種類：戒指\n稀有度：稀有"),
        ("Korean", "아이템 종류: 반지\n아이템 희귀도: 희귀"),
    ):
        assert f"wrote in {language}" in agent._language_directive(f"Is this any good?\n{item}")
