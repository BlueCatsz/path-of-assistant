"""Choices the user makes in the app's Settings dialog, saved between runs.

Kept in ``backend/data/app_settings.json`` rather than in memory because the tools that read
them (``scripts/poe2_tool.py``, ``mcp_server.py``) run as separate processes.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.tools import trade_price

router = APIRouter()

PRICE_CHECK_RISK_NOTE = (
    "Runs your trade search and reads the cheapest listings through the trade site's undocumented "
    "API (api/trade2). Grinding Gear Games' developer rules say endpoints outside their documented "
    "API must not be used, and they do not approve third-party tools. The requests carry no login "
    "and stay far below the rate limit, and no account action over a price check is documented, "
    "but the risk is yours: at minimum a temporary trade-site block for your IP if a limit is hit."
)


OPEN_IN_APP_WINDOW_KEY = "open_in_app_window"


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


def current_settings() -> dict[str, Any]:
    status = trade_price.price_check_status()
    saved = _read(trade_price.SETTINGS_FILE)
    open_in_app_window = saved.get(OPEN_IN_APP_WINDOW_KEY)
    return {
        "trade_price_check": {
            "enabled": status["enabled"],
            # "environment" means the process was started with TRADE_PRICE_CHECK_ENABLED set:
            # that wins over the saved choice, so the switch cannot change it.
            "source": status["source"],
            "locked": status["source"] == "environment",
            "risk_note": PRICE_CHECK_RISK_NOTE,
        },
        "open_in_app_window": open_in_app_window if isinstance(open_in_app_window, bool) else True,
    }


class SettingsPatch(BaseModel):
    trade_price_check_enabled: bool | None = None
    open_in_app_window: bool | None = None


@router.get("/api/settings")
async def get_settings_endpoint() -> dict[str, Any]:
    return current_settings()


@router.put("/api/settings")
async def update_settings_endpoint(patch: SettingsPatch) -> dict[str, Any]:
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
    return current_settings()
