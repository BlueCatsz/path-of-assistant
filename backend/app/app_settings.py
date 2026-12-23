"""Choices the user makes in the app's Settings dialog, saved between runs.

Kept in ``backend/data/app_settings.json`` rather than in memory because the tools that read
them (``scripts/poe2_tool.py``, ``mcp_server.py``) run as separate processes.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Literal, get_args

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from app.clean_json import CleanJSONRoute
from app.config import CliProvider, get_settings
from app.local_llm import get_local_llm_status, is_local_llm_reachable, unload_local_llm_models
from app.tools import trade_price

router = APIRouter(route_class=CleanJSONRoute)

PRICE_CHECK_RISK_NOTE = (
    "Runs your trade search and reads the cheapest listings through the trade site's undocumented "
    "API (api/trade2). Grinding Gear Games' developer rules say endpoints outside their documented "
    "API must not be used, and they do not approve third-party tools. The requests carry no login "
    "and stay far below the rate limit, and no account action over a price check is documented, "
    "but the risk is yours: at minimum a temporary trade-site block for your IP if a limit is hit."
)


OPEN_IN_APP_WINDOW_KEY = "open_in_app_window"
SELECTED_MODELS_KEY = "selected_models"
UI_LANGUAGE_KEY = "ui_language"

UiLanguage = Literal["en", "tr", "de", "fr", "es", "pt", "ru", "ja", "ko", "zh-TW"]

CLI_LABELS = {
    "agy": "Antigravity (agy)",
    "codex": "Codex CLI",
    "claude": "Claude Code",
    "opencode": "OpenCode",
    "cursor": "Cursor Agent",
    "copilot": "GitHub Copilot CLI",
    "qwen": "Qwen Code",
    "amp": "Amp",
    "goose": "Goose",
    "ollama": "Ollama / Local OpenAI",
}
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+\[\]-]{0,119}")


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_setting(key: str, value: Any, path: Path | None = None) -> None:
    """Merge one value into the settings file (atomic replace, so a reader never sees half a file)."""
    path = path or trade_price.SETTINGS_FILE
    data = _read(path)
    data[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _saved_models(saved: dict[str, Any]) -> dict[str, str]:
    """The model picked for each CLI. v1.7 could only save agy's, under its own key."""
    models = {"agy": saved.get("agy_selected_model")}
    if isinstance(saved.get(SELECTED_MODELS_KEY), dict):
        models.update(saved[SELECTED_MODELS_KEY])
    return {
        cli: model
        for cli, model in models.items()
        if cli in get_args(CliProvider) and isinstance(model, str) and _MODEL_RE.fullmatch(model)
    }


def apply_saved_cli_choices() -> None:
    """Put the saved CLI choices over the ones from ``.env``, in the settings every chat turn reads."""
    saved = _read(trade_price.SETTINGS_FILE)
    settings = get_settings()
    provider = saved.get("cli_provider")
    if provider in get_args(CliProvider):
        settings.cli_provider = provider
    fallback = saved.get("cli_fallback_provider")
    if fallback == "" or fallback in get_args(CliProvider):
        settings.cli_fallback_provider = fallback
    settings.selected_models = _saved_models(saved)


def _cli_installed(provider: str) -> bool:
    settings = get_settings()
    if shutil.which(settings.cli_bin_for(provider)):
        return True
    return provider == "ollama" and is_local_llm_reachable(settings.ollama_base_url)


def _cli_changes(patch: SettingsPatch) -> dict[str, Any]:
    """Check the requested CLI choices and return the values to save."""
    settings = get_settings()
    changes: dict[str, Any] = {}
    if patch.cli_provider is not None and patch.cli_provider != settings.cli_provider:
        changes["cli_provider"] = patch.cli_provider
        # Choosing the current fallback as the main CLI swaps the two
        if patch.cli_fallback_provider is None and patch.cli_provider == settings.fallback_cli_provider():
            old = settings.cli_provider
            changes["cli_fallback_provider"] = old if _cli_installed(old) else ""
    if patch.cli_fallback_provider is not None:
        changes["cli_fallback_provider"] = patch.cli_fallback_provider
    if patch.cli_model is not None:
        saved = _saved_models(_read(trade_price.SETTINGS_FILE))
        # An empty value is kept: it also switches off the agy model a v1.7 file may still hold
        changes[SELECTED_MODELS_KEY] = {**saved, patch.cli_model.cli: patch.cli_model.model}

    for key in ("cli_provider", "cli_fallback_provider"):
        chosen = changes.get(key)
        if chosen and not _cli_installed(chosen):
            raise HTTPException(status_code=409, detail=f"{CLI_LABELS[chosen]} is not installed on this computer.")
    if changes.get("cli_fallback_provider") == changes.get("cli_provider", settings.cli_provider):
        raise HTTPException(status_code=409, detail="The fallback CLI must differ from the main one.")
    return changes


def current_settings() -> dict[str, Any]:
    status = trade_price.price_check_status()
    saved = _read(trade_price.SETTINGS_FILE)
    open_in_app_window = saved.get(OPEN_IN_APP_WINDOW_KEY)
    ui_language = saved.get(UI_LANGUAGE_KEY)
    settings = get_settings()
    return {
        "trade_price_check": {
            "enabled": status["enabled"],
            # "environment" means the process was started with TRADE_PRICE_CHECK_ENABLED set:
            # that wins over the saved choice, so the switch cannot change it.
            "source": status["source"],
            "locked": status["source"] == "environment",
            "risk_note": PRICE_CHECK_RISK_NOTE,
        },
        "cli": {
            "provider": settings.cli_provider,
            "fallback": settings.fallback_cli_provider() or "",
            "models": settings.selected_models,
            "tier": "local" if settings.cli_provider == "ollama" else "cloud_cli",
            "active_models": settings.active_cli_models(),
            "base_url": settings.ollama_base_url if settings.cli_provider == "ollama" else "",
            "context_profile": settings.context_profile,
            "local_llm": get_local_llm_status(settings.ollama_base_url, api_key=settings.ollama_api_key),
            "options": [
                {"id": cli, "label": CLI_LABELS[cli], "installed": _cli_installed(cli)}
                for cli in get_args(CliProvider)
            ],
        },
        "open_in_app_window": open_in_app_window if isinstance(open_in_app_window, bool) else True,
        "ui_language": ui_language if ui_language in get_args(UiLanguage) else "en",
    }


class CliModelChoice(BaseModel):
    cli: CliProvider
    model: str  # "" = choose automatically

    @field_validator("model")
    @classmethod
    def _valid_model(cls, value: str) -> str:
        value = value.strip()
        # Passed to the CLI as an argument, so it must not look like a flag
        if value and not _MODEL_RE.fullmatch(value):
            raise ValueError("Invalid model name.")
        return value


class SettingsPatch(BaseModel):
    trade_price_check_enabled: bool | None = None
    open_in_app_window: bool | None = None
    ui_language: UiLanguage | None = None
    cli_provider: CliProvider | None = None
    cli_fallback_provider: CliProvider | Literal[""] | None = None  # "" = no fallback
    cli_model: CliModelChoice | None = None


class UnloadLocalLlmRequest(BaseModel):
    model: str | None = None


@router.get("/api/local-llm/status")
async def get_local_llm_status_endpoint() -> dict[str, Any]:
    """Report whether any local Ollama model is currently loaded in GPU VRAM."""
    settings = get_settings()
    # Blocking httpx call (up to its timeout when Ollama is down): keep it off the event loop.
    return await asyncio.to_thread(get_local_llm_status, settings.ollama_base_url, api_key=settings.ollama_api_key)


@router.post("/api/local-llm/unload")
async def unload_local_llm_endpoint(req: UnloadLocalLlmRequest | None = None) -> dict[str, Any]:
    """Immediately unload one or all loaded local Ollama models from GPU VRAM."""
    settings = get_settings()
    return await asyncio.to_thread(
        unload_local_llm_models,
        settings.ollama_base_url,
        model=req.model if req else None,
        api_key=settings.ollama_api_key,
    )


@router.get("/api/settings")
async def get_settings_endpoint() -> dict[str, Any]:
    # current_settings() probes the local LLM server (reachability + /api/ps) with blocking httpx.
    return await asyncio.to_thread(current_settings)


async def _free_local_model(previous_provider: str) -> None:
    """Give the GPU its memory back at once when switching away from a local model."""
    settings = get_settings()
    if previous_provider == "ollama" and settings.cli_provider != "ollama":
        await asyncio.to_thread(unload_local_llm_models, settings.ollama_base_url, api_key=settings.ollama_api_key)


@router.put("/api/settings")
async def update_settings_endpoint(patch: SettingsPatch) -> dict[str, Any]:
    previous_provider = get_settings().cli_provider
    if patch.trade_price_check_enabled is not None:
        if trade_price.price_check_status()["source"] == "environment":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"The live price check is fixed by the {trade_price.ENABLE_ENV} environment "
                    "variable this app was started with. Remove it to use this switch."
                ),
            )
        try:
            save_setting(trade_price.SETTING_KEY, patch.trade_price_check_enabled)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save the setting: {exc}")
    if patch.open_in_app_window is not None:
        try:
            save_setting(OPEN_IN_APP_WINDOW_KEY, patch.open_in_app_window)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save the setting: {exc}")
    if patch.ui_language is not None:
        try:
            save_setting(UI_LANGUAGE_KEY, patch.ui_language)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save the setting: {exc}")
    cli_changes = _cli_changes(patch)
    if cli_changes:
        try:
            for key, value in cli_changes.items():
                save_setting(key, value)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save the setting: {exc}")
        finally:
            apply_saved_cli_choices()
        await _free_local_model(previous_provider)
    return await asyncio.to_thread(current_settings)
