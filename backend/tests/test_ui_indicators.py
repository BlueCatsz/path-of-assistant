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


async def _collect_chat(**kwargs):
    async for _ in agent.stream_poe2_chat(
        history=[{"role": "user", "content": "Check my level"}],
        **kwargs,
    ):
        pass


def test_ollama_drops_poisoned_json_prior_turns_and_compacts_skill_prose():
    from app import pob_details

    history = [
        {"role": "user", "content": "rate my build"},
        {"role": "assistant", "content": '{"name": "poe2_wiki_search", "arguments": {"query": "test"}}'},
        {"role": "assistant", "content": '```json\n{"name": "poe2_tree_search", "arguments": {}}\n```'},
        {"role": "assistant", "content": "Your Fire Resistance is 72%."},
        {"role": "user", "content": "What next?"},
    ]
    msgs = agent._build_ollama_messages(history, sources_mode="wiki_only")
    assistant_msgs = [m["content"] for m in msgs if m["role"] == "assistant"]
    assert assistant_msgs == ["Your Fire Resistance is 72%."]

    skill_details = [
        {
            "main": True,
            "enabled": True,
            "stats": {"CombinedDPS": 12701.7, "ManaCost": 24},
            "gems": [
                {
                    "name": "Crossbow Shot",
                    "level": 20,
                    "quality": 20,
                    "description": "Fires a bolt from your crossbow dealing massive physical damage. " * 20,
                    "effects": ["Deals 180% Attack Damage"],
                }
            ],
        }
    ]
    on_demand: list[str] = []
    compact_lines = "\n".join(pob_details._skills(skill_details, compact=True, on_demand=on_demand))
    full_lines = "\n".join(pob_details._skills(skill_details, compact=False))
    assert "Crossbow Shot" in compact_lines
    assert "CombinedDPS=12701.7" in compact_lines
    assert "Deals 180% Attack Damage" in compact_lines
    assert "Fires a bolt" not in compact_lines
    assert any("prose descriptions" in entry for entry in on_demand)
    assert len(compact_lines) < len(full_lines) // 2


def test_setup_status_endpoint_warns_on_small_local_model(monkeypatch):
    from app import main as app_main

    client = TestClient(app_main.app)
    small_cfg = Settings(
        _env_file=None,
        cli_provider="ollama",
        ollama_base_url="http://127.0.0.1:11434/v1",
        ollama_auto_model="qwen2.5-coder:7b",
        context_profile="compact",
    )
    monkeypatch.setattr(app_main, "get_settings", lambda: small_cfg)
    monkeypatch.setattr(
        app_main,
        "list_cli_models",
        lambda _p: [
            {"id": "qwen2.5-coder:7b", "label": "qwen2.5-coder:7b"},
            {"id": "qwen2.5-coder:14b", "label": "qwen2.5-coder:14b"},
        ],
    )
    monkeypatch.setattr(app_main, "find_local_pob2_builds", lambda: [])
    monkeypatch.setattr(app_main.overlay_hub, "poll_client_log", lambda: {"found": False})
    data = client.get("/api/setup/status").json()
    assert data["ai"]["tier"] == "local"
    assert data["ai"]["active_model"] == "qwen2.5-coder:7b"
    assert "qwen2.5-coder:14b" in data["ai"]["warning"]
    assert data["pob2"]["builds_count"] == 0
    assert data["session"]["has_build"] is False


def test_local_llm_vram_status_unload_and_auto_unload_on_switch(monkeypatch):
    from app import local_llm

    calls: list[tuple[str, str, dict | None]] = []

    class FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get(self, url: str):
            calls.append(("GET", url, None))
            return FakeResp(
                200,
                {
                    "models": [
                        {
                            "name": "qwen2.5-coder:14b",
                            "size": 9 * 1024**3,
                            "size_vram": int(9.0 * 1024**3),
                            "expires_at": "2026-12-20T20:00:00Z",
                        }
                    ]
                },
            )

        def post(self, url: str, json: dict | None = None):
            calls.append(("POST", url, json))
            return FakeResp(200, {"done": True})

    monkeypatch.setattr(local_llm.httpx, "Client", FakeClient)
    status = local_llm.get_local_llm_status("http://127.0.0.1:11434/v1")
    assert status["reachable"] is True
    assert status["loaded_count"] == 1
    assert status["vram_gb"] == 9.0
    assert status["loaded_models"][0]["name"] == "qwen2.5-coder:14b"

    unloaded = local_llm.unload_local_llm_models("http://127.0.0.1:11434/v1")
    assert unloaded["unloaded"] == ["qwen2.5-coder:14b"]
    assert ("POST", "http://127.0.0.1:11434/api/generate", {"model": "qwen2.5-coder:14b", "keep_alive": 0}) in calls

    # Switching away from ollama in PUT /api/settings auto-unloads VRAM
    app = FastAPI()
    app.include_router(app_settings.router)
    client = TestClient(app)
    cfg = Settings(_env_file=None, cli_provider="ollama", ollama_base_url="http://127.0.0.1:11434/v1")
    unload_calls: list[str] = []
    monkeypatch.setattr(app_settings, "get_settings", lambda: cfg)
    monkeypatch.setattr(app_settings, "save_setting", lambda k, v: setattr(cfg, k, v) if k == "cli_provider" else None)
    monkeypatch.setattr(app_settings, "apply_saved_cli_choices", lambda: None)
    monkeypatch.setattr(app_settings, "_cli_installed", lambda _c: True)
    monkeypatch.setattr(app_settings, "get_local_llm_status", lambda *_a, **_k: {"reachable": True, "loaded_count": 0, "vram_bytes": 0, "vram_gb": 0.0, "loaded_models": []})
    monkeypatch.setattr(app_settings, "unload_local_llm_models", lambda url, **_k: unload_calls.append(url) or {"unloaded": []})
    resp = client.put("/api/settings", json={"cli_provider": "agy"})
    assert resp.status_code == 200
    assert unload_calls == ["http://127.0.0.1:11434/v1"]


def test_item_upgrades_endpoint_applies_budget_and_drops_unresolved_links(monkeypatch):
    from app import main as app_main

    captured_specs: list[dict] = []

    async def fake_link(spec: dict):
        captured_specs.append(spec)
        if spec.get("category") == "helmet":
            return {"url": "https://www.pathofexile.com/trade2/search/poe2/x?q=1", "unresolved": []}
        return {"url": "https://www.pathofexile.com/trade2/search/poe2/x?q=2", "unresolved": ["bad stat"]}

    monkeypatch.setattr(app_main, "_session_build_xml", lambda _sid: "<PathOfBuilding2/>")

    async def fake_audit(_xml):
        return {"base": {}, "slots": [], "level": 92}

    monkeypatch.setattr(app_main, "_audit_items", fake_audit)
    monkeypatch.setattr(
        app_main,
        "find_upgrades",
        lambda *_a, **_k: [
            {
                "slot": "helmet",
                "gain": 12.0,
                "trade_spec": {"category": "helmet", "stats": []},
                "weighted_trade_spec": {"category": "helmet", "stat_mode": "weight", "sort_by_weight": True, "stats": []},
            },
            {
                "slot": "boots",
                "gain": 8.0,
                "trade_spec": {"category": "boots", "stats": []},
                "weighted_trade_spec": {"category": "boots", "stat_mode": "weight", "sort_by_weight": True, "stats": []},
            },
        ],
    )
    monkeypatch.setattr(app_main, "build_trade_search_link", fake_link)

    client = TestClient(app_main.app)
    resp = client.post(
        "/api/item-upgrades",
        json={"session_id": "abc", "max_price": 50, "currency": "exalted", "limit": 2},
    )
    assert resp.status_code == 200
    ups = resp.json()["upgrades"]
    assert len(ups) == 2
    assert ups[0]["trade_url"] == "https://www.pathofexile.com/trade2/search/poe2/x?q=1"
    assert ups[0]["weighted_trade_url"] == "https://www.pathofexile.com/trade2/search/poe2/x?q=1"
    assert ups[1]["trade_url"] is None
    assert ups[1]["trade_unresolved"] == ["bad stat"]
    assert captured_specs[0]["max_price"] == 50
    assert captured_specs[0]["price_currency"] == "exalted"
    assert captured_specs[1]["stat_mode"] == "weight"


def test_weighted_trade_query_res_warnings_and_live_upgrade_ranking(monkeypatch):
    from app import item_upgrades, live_upgrades
    from app.tools import trade, trade_price

    # 1. Weighted Sum query matches PoE2's official `type: "weight"` format and sorts by statgroup.0 desc
    fake_data = {
        "leagues": [{"id": "Test League", "text": "Test League", "realm": "poe2"}],
        "stats": [
            {
                "id": "explicit",
                "label": "Explicit",
                "entries": [
                    {"id": "explicit.stat_3299347043", "text": "# to maximum Life", "type": "explicit"},
                    {"id": "explicit.stat_3372524247", "text": "#% to Fire Resistance", "type": "explicit"},
                ],
            }
        ],
        "items": [],
        "filters": [
            {
                "id": "type_filters",
                "filters": [
                    {"id": "category", "option": {"options": [{"id": "accessory.ring", "text": "Ring"}]}}
                ],
            }
        ],
    }
    w_spec = item_upgrades.weighted_trade_spec(
        "Ring",
        [
            {"lines": ["+(60-79) to maximum Life"], "gain": 8.5},
            {"lines": ["+(30-35)% to Fire Resistance"], "gain": 4.2},
        ],
        92,
    )
    built = trade.build_trade_query(w_spec, fake_data)
    sg = built["query"]["query"]["stats"][0]
    assert sg["type"] == "weight"
    assert sg["filters"][0]["value"]["weight"] == 8.5
    assert built["query"]["sort"] == {"statgroup.0": "desc"}

    # 2. Resistance cap break warning flags Lightning dropping below 75%
    res_warns = item_upgrades._res_cap_warnings(
        {"FireResist": 80, "ColdResist": 75, "LightningResist": 75},
        {"FireResist": 75, "ColdResist": 75, "LightningResist": 69},
    )
    assert res_warns == ["Lightning Res drops below cap: 75% -> 69% (needs +6%)"]

    # 3. Listing -> PoE 2 clipboard text
    text = live_upgrades.listing_to_item_text(
        {
            "item": {
                "frameType": 2,
                "name": "Storm Band",
                "typeLine": "Prismatic Ring",
                "ilvl": 82,
                "implicitMods": ["+10% to all Elemental Resistances"],
                "explicitMods": ["+78 to maximum Life", "+32% to Lightning Resistance"],
            }
        }
    )
    assert "Rarity: RARE" in text
    assert "Storm Band" in text
    assert "+78 to maximum Life" in text

    # 4. Opt-in gate blocks live search when Live price check is OFF
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: False)
    gated = asyncio.run(
        live_upgrades.find_best_live_upgrades("<PathOfBuilding2/>", total_budget=22, currency="divine")
    )
    assert gated["error"] == "price_check_disabled"


def test_pob_trade_url_roundtrip_and_weight_parsing():
    import base64
    import gzip
    import json

    from app.live_upgrades import parse_stat_weights, resolve_pob_slot
    from app.tools.trade import encode_pob_trade_url

    assert resolve_pob_slot("leftRing") == "Ring 1"
    assert resolve_pob_slot("chest") == "Body Armour"
    assert resolve_pob_slot("crossbow") == "Weapon 1"
    assert parse_stat_weights("HitDPS:1.0,EHP:0.4") == [
        {"stat": "TotalDPS", "weightMult": 1.0},
        {"stat": "TotalEHP", "weightMult": 0.4},
    ]

    sample = {"status": {"option": "securable"}, "stats": [{"type": "weight", "value": {"min": 348.18}, "filters": []}]}
    url = encode_pob_trade_url("Conquerors of Wraeclast", sample)
    assert "/trade2/search/poe2/Conquerors%20of%20Wraeclast/H4sI" in url
    tok = url.rsplit("/", 1)[1]
    tok += "=" * ((4 - len(tok) % 4) % 4)
    decoded = json.loads(gzip.decompress(base64.urlsafe_b64decode(tok)))
    assert decoded == sample
