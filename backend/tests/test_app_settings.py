"""The Settings dialog's saved choices, and how the price-check switch reads them."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import app_settings
from app.tools import trade_price


@pytest.fixture
def client(monkeypatch, tmp_path):
    """An app with only the settings routes, pointed at a throwaway settings file and no .env."""
    monkeypatch.delenv(trade_price.ENABLE_ENV, raising=False)
    monkeypatch.setattr(trade_price, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(trade_price, "SETTINGS_FILE", tmp_path / "data" / "app_settings.json")
    app = FastAPI()
    app.include_router(app_settings.router)
    return TestClient(app)


def test_price_check_is_off_until_switched_on_and_the_choice_is_saved(client):
    first = client.get("/api/settings").json()["trade_price_check"]
    assert first["enabled"] is False and first["source"] == "default" and first["locked"] is False
    assert "undocumented" in first["risk_note"] and "risk is yours" in first["risk_note"]

    on = client.put("/api/settings", json={"trade_price_check_enabled": True}).json()["trade_price_check"]
    assert on["enabled"] is True and on["source"] == "settings"
    # Saved to disk, so a separate process (the CLI tool, the MCP server) sees it too.
    assert json.loads(trade_price.SETTINGS_FILE.read_text(encoding="utf-8")) == {"trade_price_check_enabled": True}
    assert trade_price.price_check_enabled() is True

    off = client.put("/api/settings", json={"trade_price_check_enabled": False}).json()["trade_price_check"]
    assert off["enabled"] is False and off["source"] == "settings"
    assert trade_price.price_check_enabled() is False


def test_saved_choice_wins_over_the_env_file(client, tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("TRADE_PRICE_CHECK_ENABLED=true\n", encoding="utf-8")
    monkeypatch.setattr(trade_price, "ENV_FILE", env_file)
    assert trade_price.price_check_status() == {"enabled": True, "source": "env_file"}

    client.put("/api/settings", json={"trade_price_check_enabled": False})
    assert trade_price.price_check_status() == {"enabled": False, "source": "settings"}


def test_environment_variable_locks_the_switch(client, monkeypatch):
    monkeypatch.setenv(trade_price.ENABLE_ENV, "false")
    state = client.get("/api/settings").json()["trade_price_check"]
    assert state == {**state, "enabled": False, "source": "environment", "locked": True}

    res = client.put("/api/settings", json={"trade_price_check_enabled": True})
    assert res.status_code == 409 and trade_price.ENABLE_ENV in res.json()["detail"]
    assert not trade_price.SETTINGS_FILE.exists()


def test_saving_keeps_other_keys_and_survives_a_corrupt_file(client):
    trade_price.SETTINGS_FILE.parent.mkdir(parents=True)
    trade_price.SETTINGS_FILE.write_text('{"something_else": 1}', encoding="utf-8")
    client.put("/api/settings", json={"trade_price_check_enabled": True})
    assert json.loads(trade_price.SETTINGS_FILE.read_text(encoding="utf-8")) == {
        "something_else": 1,
        "trade_price_check_enabled": True,
    }

    trade_price.SETTINGS_FILE.write_text("{not json", encoding="utf-8")
    assert trade_price.price_check_enabled() is False
    client.put("/api/settings", json={"trade_price_check_enabled": True})
    assert trade_price.price_check_enabled() is True


def test_an_empty_patch_changes_nothing(client):
    assert client.put("/api/settings", json={}).json()["trade_price_check"]["source"] == "default"
    assert not trade_price.SETTINGS_FILE.exists()


def test_open_in_app_window_defaults_true_and_persists(client):
    assert client.get("/api/settings").json()["open_in_app_window"] is True

    off = client.put("/api/settings", json={"open_in_app_window": False}).json()
    assert off["open_in_app_window"] is False
    assert json.loads(trade_price.SETTINGS_FILE.read_text(encoding="utf-8")) == {
        "open_in_app_window": False
    }

    on = client.put("/api/settings", json={"open_in_app_window": True}).json()
    assert on["open_in_app_window"] is True
