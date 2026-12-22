"""What the Setup window checks: Path of Building 2, the game log, the AI, and the open session's build and guide."""

from __future__ import annotations

import re
from typing import Any

from app.build_guardrails import evaluate_build_guardrails
from app.build_guide import build_level
from app.cli_models import list_cli_models
from app.config import Settings, get_settings
from app.overlay_state import overlay_hub
from app.pob_engine import find_pob2_install
from app.pob_parser import find_local_pob2_builds

_MODEL_SIZE_RE = re.compile(r":(\d+(?:\.\d+)?)b\b", re.I)
# Billions of parameters: a model up to the first is weak with a whole build, one from the second on copes
_SMALL_MODEL, _CAPABLE_MODEL = 8, 14
_LISTED_BUILDS = 25


def _pob2() -> dict[str, Any]:
    install, builds = find_pob2_install(), find_local_pob2_builds()
    return {
        "found": bool(install),
        "install_dir": str(install or ""),
        "builds_count": len(builds),
        "builds": builds[:_LISTED_BUILDS],
    }


def _client_log(level: int) -> dict[str, Any]:
    log = overlay_hub.poll_client_log() or {}
    logged = log.get("character_level")
    return {
        "found": bool(log.get("found")),
        "zone": log.get("zone") or "",
        "area_level": log.get("area_level"),
        "character_level": logged,
        # The game logs level-ups only, so after levelling on another PC the log is behind the build
        "stale_vs_build": bool(logged and int(logged) < level),
    }


def _model_size(name: str) -> float:
    size = _MODEL_SIZE_RE.search(name)
    return float(size[1]) if size else 0.0


def _ai_warning(settings: Settings, model: str, installed: list[str]) -> dict[str, str] | None:
    """What stands in the way of good answers from a local model: ``{"code", ...}``, worded by the app."""
    if not installed:
        return {"code": "unreachable", "url": settings.ollama_base_url}
    better = next((name for name in installed if _model_size(name) >= _CAPABLE_MODEL), None)
    if better and 0 < _model_size(model) <= _SMALL_MODEL:
        return {"code": "small_model", "model": model, "better": better}
    return None


def _ai() -> dict[str, Any]:
    settings = get_settings()
    provider = settings.cli_provider
    # A model picked in the settings answers whatever the chat mode is
    model = settings.selected_models.get(provider) or settings.cli_models_for(provider).get("auto") or ""
    local = provider == "ollama"
    return {
        "provider": provider,
        "tier": "local" if local else "cloud_cli",
        "active_model": model,
        "warning": _ai_warning(settings, model, [m["id"] for m in list_cli_models(provider)]) if local else None,
    }


def setup_status(build: dict[str, Any] | None, guide: dict[str, Any] | None) -> dict[str, Any]:
    """The checklist for the open session's ``build`` and ``guide``. Reads files and may ask the local AI server."""
    level = build_level(build) if build else 0
    return {
        "pob2": _pob2(),
        "client_log": _client_log(level),
        "ai": _ai(),
        "session": {
            "has_build": bool(build),
            "build_title": (build or {}).get("title") or "",
            "build_level": level or None,
            "has_guide": bool(guide),
            "guide_name": (guide or {}).get("name") or "",
            "guide_stages_count": len((guide or {}).get("stages") or []),
            "guardrails_count": len(evaluate_build_guardrails(build, guide).get("warnings") or []) if build else 0,
        },
    }
