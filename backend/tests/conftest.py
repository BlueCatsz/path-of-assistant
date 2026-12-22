import pytest


@pytest.fixture(autouse=True)
def _no_real_pob2_engine(monkeypatch):
    """Keep unit tests from booting the user's real Path of Building 2 install.

    The integration test in test_pob_engine.py builds its own PobEngine instance.
    """
    from app.pob_engine import pob_engine

    monkeypatch.setattr(pob_engine, "warm_up", lambda: None)
    monkeypatch.setattr(pob_engine, "available", lambda: True)
    monkeypatch.setattr(pob_engine, "compare_item", lambda build_xml, item_text: None)
    monkeypatch.setattr(pob_engine, "skill_details", lambda build_xml: None)
    monkeypatch.setattr(pob_engine, "all_gems", lambda: None)
    monkeypatch.setattr(pob_engine, "audit_items", lambda build_xml: None)
    monkeypatch.setattr(pob_engine, "try_mods", lambda build_xml, slot, variants: None)
    monkeypatch.setattr(pob_engine, "equip_item", lambda build_xml, item_text, slot: None)


@pytest.fixture(autouse=True)
def _isolate_debug_trace_log(monkeypatch, tmp_path):
    """Prevent pytest runs from writing fake turns into backend/data/debug_turns.jsonl."""
    from app import debug_trace

    monkeypatch.setattr(debug_trace, "TRACE_LOG_PATH", tmp_path / "debug_turns.jsonl")


@pytest.fixture(autouse=True)
def _no_real_exchange_rates(monkeypatch):
    """Live lookups refresh the app's exchange rates: never from the real price site in a test."""
    from app import live_upgrades
    from app.economy_cache import economy_cache

    async def offline(*_args, **_kwargs):
        return False, "offline in tests"

    monkeypatch.setattr(economy_cache, "refresh", offline)
    monkeypatch.setattr(live_upgrades, "_rates_failed_at", float("-inf"))
