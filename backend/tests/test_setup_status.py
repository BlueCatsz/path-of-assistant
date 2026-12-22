"""The Setup window's checklist, and what happens to the session when a Mobalytics build comes in."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app import setup_status as module
from app.config import Settings
from app.sessions import SessionStore


@pytest.fixture
def pc(monkeypatch):
    """A PC with PoB2, one saved build and a game log; the AI is set per test."""
    monkeypatch.setattr(module, "find_pob2_install", lambda: "/opt/pob2")
    monkeypatch.setattr(module, "find_local_pob2_builds", lambda: [{"name": "Arc", "path": "/b/Arc.xml"}])
    monkeypatch.setattr(module.overlay_hub, "poll_client_log", lambda: {"found": True, "zone": "Ogham", "character_level": 40})
    monkeypatch.setattr(module, "get_settings", lambda: Settings(_env_file=None, cli_provider="agy"))


def _local(monkeypatch, model: str, installed: list[str]) -> dict:
    settings = Settings(_env_file=None, cli_provider="ollama", ollama_base_url="http://pc:11434/v1", ollama_auto_model=model)
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(module, "list_cli_models", lambda _provider: [{"id": name} for name in installed])
    return module.setup_status(None, None)["ai"]


def test_the_checklist_reads_every_part(pc, monkeypatch):
    monkeypatch.setattr(module, "evaluate_build_guardrails", lambda _build, _guide: {"warnings": [{}, {}, {}]})
    status = module.setup_status({"title": "Arc", "level": 90}, {"name": "Guide", "stages": [{}, {}]})
    assert status["pob2"] == {
        "found": True, "install_dir": "/opt/pob2", "builds_count": 1, "builds": [{"name": "Arc", "path": "/b/Arc.xml"}],
    }
    assert status["client_log"]["zone"] == "Ogham" and status["client_log"]["stale_vs_build"] is True
    assert status["ai"]["tier"] == "cloud_cli" and status["ai"]["warning"] is None
    session = status["session"]
    assert (session["build_level"], session["guide_name"], session["guide_stages_count"]) == (90, "Guide", 2)
    assert session["guardrails_count"] == 3


def test_without_a_session_nothing_is_loaded_and_no_level_is_old(pc):
    status = module.setup_status(None, None)
    assert status["session"]["has_build"] is False and status["session"]["build_level"] is None
    assert status["client_log"]["stale_vs_build"] is False


@pytest.mark.parametrize("model, installed, warning", [
    ("qwen2.5-coder:7b", ["qwen2.5-coder:7b", "qwen2.5-coder:14b"],
     {"code": "small_model", "model": "qwen2.5-coder:7b", "better": "qwen2.5-coder:14b"}),
    ("qwen2.5-coder:7b", ["qwen2.5-coder:7b"], None),
    ("qwen2.5-coder:14b", ["qwen2.5-coder:14b", "qwen3:32b"], None),
    ("my-model.gguf", ["my-model.gguf", "qwen3:32b"], None),
    ("gemma3:4b", [], {"code": "unreachable", "url": "http://pc:11434/v1"}),
])
def test_a_local_model_is_warned_about_when_a_better_one_is_installed(pc, monkeypatch, model, installed, warning):
    ai = _local(monkeypatch, model, installed)
    assert (ai["tier"], ai["active_model"], ai["warning"]) == ("local", model, warning)


def test_a_model_picked_in_the_settings_is_the_one_checked(pc, monkeypatch):
    picked = Settings(
        _env_file=None, cli_provider="ollama", ollama_auto_model="qwen3:32b", selected_models={"ollama": "qwen2.5:3b"}
    )
    monkeypatch.setattr(module, "get_settings", lambda: picked)
    monkeypatch.setattr(module, "list_cli_models", lambda _provider: [{"id": "qwen2.5:3b"}, {"id": "qwen3:32b"}])
    ai = module.setup_status(None, None)["ai"]
    assert ai["active_model"] == "qwen2.5:3b" and ai["warning"]["code"] == "small_model"


@pytest.fixture
def client(monkeypatch, tmp_path):
    store = SessionStore(tmp_path / "s.db")
    monkeypatch.setattr(main_mod, "session_store", store)
    build = {"title": "Guide build", "url": "https://mobalytics.gg/x", "variants": []}

    async def fetched(_url):
        return dict(build)

    monkeypatch.setattr(main_mod, "fetch_and_parse_mobalytics_build", fetched)
    monkeypatch.setattr(main_mod, "parse_mobalytics_html", lambda _html, _label: dict(build))
    client = TestClient(main_mod.app)
    client.store = store
    return client


@pytest.mark.parametrize("route, body", [
    ("/api/mobalytics/parse", {"url": "https://mobalytics.gg/poe-2/builds/x"}),
    ("/api/mobalytics/parse-html", {"html": "<html></html>"}),
])
def test_a_guide_build_fills_an_empty_chat_and_never_replaces_another_build(client, route, body):
    empty = client.store.create_session()["id"]
    first = client.post(route, json={**body, "session_id": empty}).json()["session"]
    assert first["id"] == empty and first["title"] == "Guide build — Chat 1"
    second = client.post(route, json={**body, "session_id": empty}).json()["session"]
    assert second["id"] != empty and second["title"] == "Guide build — New Chat"
    assert second["env_key"] == "https://mobalytics.gg/x"


def test_only_a_link_makes_a_chat_when_none_is_open(client):
    link = client.post("/api/mobalytics/parse", json={"url": "https://mobalytics.gg/poe-2/builds/x"}).json()
    assert link["session"]["title"] == "Guide build — Chat 1"
    assert client.post("/api/mobalytics/parse-html", json={"html": "<html></html>"}).json()["session"] is None


@pytest.mark.parametrize("error", [ValueError("no build in it"), RuntimeError("broken")])
def test_a_page_that_cannot_be_read_says_why(client, monkeypatch, error):
    def broken(*_args):
        raise error

    monkeypatch.setattr(main_mod, "parse_mobalytics_html", broken)
    answer = client.post("/api/mobalytics/parse-html", json={"html": "<html></html>"})
    assert answer.status_code == 400 and str(error) in answer.json()["detail"]


def test_the_live_lookup_gets_what_the_guide_wants_in_that_slot(client, monkeypatch):
    asked = {}

    async def lookup(xml, **options):
        asked.update(options, xml=xml)
        return {"winner": None}

    monkeypatch.setattr(main_mod, "find_best_live_upgrades", lookup)
    monkeypatch.setattr(main_mod, "_session_build_xml", lambda _sid: "<x/>")
    monkeypatch.setattr(main_mod, "guide_view", lambda *_a: {"slots": {"leftRing": {"want": "Life"}}})
    sid = client.store.create_session(loaded_build={"title": "B"})["id"]
    request = {"session_id": sid, "total_budget": 10, "slot": "leftRing"}
    assert client.post("/api/item-find-best", json=request).json() == {"winner": None}
    assert asked["guide_slot"] is None
    client.store.set_guide(client.store.get_session(sid), {"name": "G", "stages": []})
    client.post("/api/item-find-best", json=request)
    assert asked["guide_slot"] == {"want": "Life"} and asked["xml"] == "<x/>"


def test_the_weighted_link_leaves_the_long_filter_list_out(client, monkeypatch):
    async def link(_xml, slot, **_options):
        return {"ok": True, "slot": slot, "url": "https://trade", "query": {"many": "filters"}}

    monkeypatch.setattr(main_mod, "generate_pob_trade_link", link)
    monkeypatch.setattr(main_mod, "_session_build_xml", lambda _sid: "<x/>")
    answer = client.post("/api/pob-trade-query", json={"session_id": "s", "slot": "Belt"}).json()
    assert answer == {"ok": True, "slot": "Belt", "url": "https://trade"}
