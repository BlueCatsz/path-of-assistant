"""How a character has grown: a few numbers of each build refreshed from Path of Building, kept on this PC.

Damage also jumps when only the configuration in Path of Building changed ("enemy is chilled"), or when
another skill is the main one. That is no progress, so each point says what of this changed before it.
"""

from __future__ import annotations

import re
from typing import Any

RESISTANCES = ("fire", "cold", "lightning", "chaos")


def progress_key(build: dict[str, Any]) -> str:
    """One history for each character in each PoB2 file. Empty for a build that is not from a file on this PC."""
    url = str(build.get("url") or "")
    return f"{url}|{build.get('pob_character') or ''}" if url.startswith("pob2-local://") else ""


def snapshot(build: dict[str, Any]) -> dict[str, Any] | None:
    """The numbers to keep, or None when the build has none."""
    stats = build.get("pob_stats") or {}
    offence, defence, resistances = (stats.get(part) or {} for part in ("offence", "defence", "resistances"))
    if not defence.get("life"):
        return None
    level = str(build.get("level") or "")
    return {
        "level": int(level) if level.isdigit() else None,
        "dps": round(offence["dps"]) if offence.get("dps") else None,  # 0: PoB2 shows none for this skill
        "life": defence["life"],
        "energy_shield": defence.get("energy_shield") or 0,
        "ehp": round(defence["ehp"]) if defence.get("ehp") else None,
        **{name: resistances.get(name) for name in RESISTANCES},
        "setup": {
            "main_skill": build.get("main_skill") or "",
            "dps_source": offence.get("dps_source") or "",
            "config": (build.get("pob_config") or {}).get("inputs") or {},
        },
    }


def points(snapshots: list[tuple[float, dict[str, Any]]]) -> list[dict[str, Any]]:
    """The history for the chart, oldest first."""
    shown = []
    before: dict[str, Any] | None = None
    for at, numbers in snapshots:
        setup = numbers.get("setup") or {}
        shown.append({
            "at": at,
            **{name: value for name, value in numbers.items() if name != "setup"},
            "main_skill": setup.get("main_skill", ""),
            "skill_changed": before is not None and _damage_of(before) != _damage_of(setup),
            "config_changed": _changed_config(before or setup, setup),
        })
        before = setup
    return shown


def _damage_of(setup: dict[str, Any]) -> tuple[Any, Any]:
    return setup.get("main_skill"), setup.get("dps_source")


def _changed_config(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    old, new = before.get("config") or {}, after.get("config") or {}
    # PoB2 leaves a switched off option out or stores it as false
    return [_option_name(name) for name in sorted({*old, *new}) if (old.get(name) or None) != (new.get(name) or None)]


def _option_name(name: str) -> str:
    """conditionEnemyChilled -> Enemy Chilled"""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", re.sub(r"^(condition|multiplier|override)(?=[A-Z])", "", name))
    return words[:1].upper() + words[1:]
