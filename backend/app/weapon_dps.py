"""Weapon DPS from a base type and its local mods.

Gear imported from PoB2 carries only the base type, quality and mods, not the
damage lines a Ctrl+C copy shows, so the overlay works the tooltip DPS out the
same way the game and PoB2 do: base damage plus flat added damage, scaled by
local increased Physical Damage and quality, times local attack speed.
Base stats come from ``data/weapon_bases.json`` (``scripts/update_weapon_bases.py``).
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

WEAPON_BASES_PATH = Path(__file__).resolve().parent.parent / "data" / "weapon_bases.json"
DAMAGE_TYPES = ("physical", "fire", "cold", "lightning", "chaos")
ELEMENTS = ("fire", "cold", "lightning")

# Only local weapon mods: "with Attacks", "to Spells" and similar global wordings never match.
_ADDS_RE = re.compile(
    r"^Adds (\d+) to (\d+) (Physical|Fire|Cold|Lightning|Chaos) Damage$", re.IGNORECASE
)
_INC_PHYS_RE = re.compile(r"^(\d+)% (increased|reduced) Physical Damage$", re.IGNORECASE)
_INC_SPEED_RE = re.compile(r"^(\d+)% (increased|reduced) Attack Speed$", re.IGNORECASE)
_FLAT_CRIT_RE = re.compile(r"^\+(\d+(?:\.\d+)?)% to Critical Hit Chance$", re.IGNORECASE)
_INC_CRIT_RE = re.compile(r"^(\d+)% (increased|reduced) Critical Hit Chance$", re.IGNORECASE)
_TAG_RE = re.compile(r"\{[^}]*\}")


@lru_cache(maxsize=1)
def load_weapon_bases() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(WEAPON_BASES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def _signed(amount: str, direction: str) -> float:
    return float(amount) * (-1 if direction.lower() == "reduced" else 1)


def weapon_dps_from_base(
    base_type: str | None, modifiers: list[str], quality: float | None = 0
) -> dict[str, Any] | None:
    """Return the tooltip DPS of a weapon, or None when ``base_type`` is not a known weapon base."""
    base = load_weapon_bases().get((base_type or "").strip())
    if not base:
        return None

    added = {t: [0.0, 0.0] for t in DAMAGE_TYPES}
    inc_phys = float(quality or 0)
    inc_speed = 0.0
    flat_crit = 0.0
    inc_crit = 0.0
    for raw in modifiers:
        mod = _TAG_RE.sub("", str(raw)).strip()
        if m := _ADDS_RE.match(mod):
            pair = added[m.group(3).lower()]
            pair[0] += float(m.group(1))
            pair[1] += float(m.group(2))
        elif m := _INC_PHYS_RE.match(mod):
            inc_phys += _signed(m.group(1), m.group(2))
        elif m := _INC_SPEED_RE.match(mod):
            inc_speed += _signed(m.group(1), m.group(2))
        elif m := _FLAT_CRIT_RE.match(mod):
            flat_crit += float(m.group(1))
        elif m := _INC_CRIT_RE.match(mod):
            inc_crit += _signed(m.group(1), m.group(2))

    aps = round(float(base["attacks_per_second"]) * (1 + inc_speed / 100.0), 2)
    ranges: dict[str, tuple[int, int]] = {}
    for dtype in DAMAGE_TYPES:
        lo = float(base.get(f"{dtype}_min") or 0) + added[dtype][0]
        hi = float(base.get(f"{dtype}_max") or 0) + added[dtype][1]
        if dtype == "physical":
            scale = 1 + inc_phys / 100.0
            lo, hi = lo * scale, hi * scale
        if hi > 0:
            ranges[dtype] = (_round_half_up(lo), _round_half_up(hi))

    def _dps(dtype: str) -> float:
        lo, hi = ranges.get(dtype, (0, 0))
        return round((lo + hi) / 2.0 * aps, 2)

    physical = _dps("physical")
    elemental = round(sum(_dps(e) for e in ELEMENTS), 2)
    chaos = _dps("chaos")
    result: dict[str, Any] = {
        "physical_dps": physical,
        "elemental_dps": elemental,
        "chaos_dps": chaos,
        "total_dps": round(physical + elemental + chaos, 2),
        "attacks_per_second": aps,
        "critical_hit_chance_pct": round(
            (float(base.get("crit_chance") or 0) + flat_crit) * (1 + inc_crit / 100.0), 2
        ),
        "source": "base_type",
    }
    for dtype, (lo, hi) in ranges.items():
        result[f"{dtype}_min"] = lo
        result[f"{dtype}_max"] = hi
        if dtype in ELEMENTS:
            result[f"{dtype}_dps"] = _dps(dtype)
    return result
