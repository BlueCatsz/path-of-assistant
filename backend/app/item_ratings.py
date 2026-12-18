"""Rate the equipped items of a PoB2 build by their own mods and by what PoB2 says they give.

Works for every build: no guide or class rules. ``pob_engine.audit_items`` supplies the stats of
the build without each item and the prefixes/suffixes the item's base can roll.

Based on the Item Analyzer contributed by homiz400-tech (pull request 14).
"""
from __future__ import annotations

import re
from typing import Any

from app.item_compare import _POB_TO_PAPERDOLL

_NUMBER = r"\d+(?:\.\d+)?"
_RANGE = re.compile(rf"(-?)\((-?{_NUMBER})-(-?{_NUMBER})\)")
_VALUE = re.compile(rf"-?\(-?{_NUMBER}--?{_NUMBER}\)|-?{_NUMBER}")

# Most prefixes + suffixes a finished item can have: flasks and charms are magic at best
_MAX_MODS = {"Flask": 2, "Charm": 2}
_DEFAULT_MAX_MODS = 6
# A mod whose tier PoB2's data cannot tell (crafted, or two mods added together) counts as average
_UNKNOWN_QUALITY = 0.5
_RATINGS = ((0.7, "Excellent"), (0.5, "Good"), (0.33, "OK"), (0.17, "Weak"), (0.0, "Very weak"))

# (stat, label, decimals, suffix); DPS is added separately because its stat depends on the build
_IMPACT_STATS = (
    ("TotalEHP", "Effective HP", 0, ""), ("Life", "Life", 0, ""), ("EnergyShield", "Energy Shield", 0, ""),
    ("Mana", "Mana", 0, ""), ("Spirit", "Spirit", 0, ""), ("Armour", "Armour", 0, ""),
    ("Evasion", "Evasion", 0, ""), ("FireResist", "Fire res", 0, "%"), ("ColdResist", "Cold res", 0, "%"),
    ("LightningResist", "Lightning res", 0, "%"), ("ChaosResist", "Chaos res", 0, "%"),
    ("LifeRegen", "Life regen/s", 1, ""), ("ManaRegen", "Mana regen/s", 1, ""),
)


def _signature(line: str) -> str:
    return re.sub(r"\s+", " ", _VALUE.sub("#", line.replace(",", ""))).strip().lower()


def _fits(line: str, template: str) -> bool:
    """True when ``line`` is ``template`` with every roll inside its range."""
    if _signature(line) != _signature(template):
        return False
    for value, part in zip(_VALUE.findall(line.replace(",", "")), _VALUE.findall(template)):
        roll = _RANGE.fullmatch(part)
        if roll:
            sign = -1 if roll[1] else 1
            low, high = sorted((sign * float(roll[2]), sign * float(roll[3])))
        else:
            low = high = float(part)
        if not low <= float(value) <= high:
            return False
    return True


def match_mods(lines: list[str], mods: list[dict[str, Any]], level: int) -> list[dict[str, Any]]:
    """Find the prefix/suffix and tier of each explicit line.

    Tier 1 is the best tier of that mod on this base. ``best_tier`` is the best one an item of
    ``level`` can have. A hybrid mod needs all its lines, and is tried before single-line mods.
    """
    families: dict[tuple, list[dict[str, Any]]] = {}
    for mod in mods:
        key = (mod["type"], mod.get("group"), tuple(_signature(t) for t in mod["lines"]))
        families.setdefault(key, []).append(mod)

    left = list(lines)
    found: list[tuple[int, dict[str, Any]]] = []
    used_groups: set[Any] = set()
    ordered = sorted(mods, key=lambda m: (-len(m["lines"]), -(m.get("level") or 0), str(m.get("id"))))
    for mod in ordered:
        if not mod["lines"] or mod.get("group") in used_groups:
            continue
        taken: list[str] = []
        for template in mod["lines"]:
            hit = next((ln for ln in left if ln not in taken and _fits(ln, template)), None)
            if hit is None:
                break
            taken.append(hit)
        else:
            key = (mod["type"], mod.get("group"), tuple(_signature(t) for t in mod["lines"]))
            levels = sorted({m.get("level") or 0 for m in families[key]}, reverse=True)
            mod_level = mod.get("level") or 0
            reachable = [lv for lv in levels if lv <= max(level, mod_level)]
            found.append((lines.index(taken[0]), {
                "type": mod["type"], "affix": mod.get("affix") or "", "lines": taken,
                "tier": levels.index(mod_level) + 1, "tiers": len(levels),
                "best_tier": levels.index(reachable[0]) + 1,
                "quality": round(1 - reachable.index(mod_level) / len(reachable), 3),
            }))
            used_groups.add(mod.get("group"))
            for line in taken:
                left.remove(line)
    for line in left:
        found.append((lines.index(line), {
            "type": None, "affix": "", "lines": [line], "tier": None, "tiers": None,
            "best_tier": None, "quality": None,
        }))
    return [entry for _, entry in sorted(found, key=lambda f: f[0])]


def removal_impact(base: dict[str, Any], without: dict[str, Any] | None, dps_stat: str) -> list[dict[str, str]] | None:
    """What the character loses (or gains) without the item; None when PoB2 could not calculate it."""
    if not without:
        return None

    def change(key: str) -> float:
        return float(without.get(key) or 0) - float(base.get(key) or 0)

    out: list[dict[str, str]] = []
    dps_before = float(base.get(dps_stat) or 0)
    if dps_before and abs(change(dps_stat)) / dps_before >= 0.0005:
        out.append({"label": "DPS", "text": f"{change(dps_stat) / dps_before * 100:+.1f}%"})
    for key, label, decimals, suffix in _IMPACT_STATS:
        diff = round(change(key), decimals)
        if diff:
            out.append({"label": label, "text": f"{diff:+,.{decimals}f}{suffix}"})
    speed = round(change("MovementSpeedMod") * 100)
    if speed:
        out.append({"label": "Move speed", "text": f"{speed:+d}%"})
    return out


def rate_item(entry: dict[str, Any], base: dict[str, Any], level: int, dps_stat: str) -> dict[str, Any]:
    impact = removal_impact(base, entry.get("without"), dps_stat)
    rarity = str(entry.get("rarity") or "").upper()
    result: dict[str, Any] = {
        "slot": _POB_TO_PAPERDOLL.get(str(entry.get("slot"))),
        "pob_slot": entry.get("slot"),
        "name": entry.get("name") or "",
        "rarity": rarity,
        "rating": None,
        "reasons": [],
        "mods": [],
        "impact": impact,
    }
    if rarity in ("UNIQUE", "RELIC"):
        result["reasons"] = ["Uniques have fixed mods, so there are no tiers to rate. Judge it by what removing it costs."]
        return result

    # PoB2 hands empty Lua tables over as [] or {}
    lines = list(entry.get("explicits") or [])
    mods = match_mods(lines, list(entry.get("mods") or []), max(level, int(entry.get("item_level") or 0)))
    result["mods"] = mods
    limit = _MAX_MODS.get(str(entry.get("type")), _DEFAULT_MAX_MODS)
    score = min(1.0, sum(_UNKNOWN_QUALITY if m["quality"] is None else m["quality"] for m in mods) / limit)
    rating = next(name for floor, name in _RATINGS if score >= floor)

    reasons = [f"{min(len(mods), limit)} of {limit} possible mods"]
    known = [m for m in mods if m["quality"] is not None]
    if known:
        weakest = min(known, key=lambda m: m["quality"])
        if weakest["tier"] > weakest["best_tier"]:
            reasons.append(
                f"Weakest roll: {weakest['lines'][0]} (T{weakest['tier']}, T{weakest['best_tier']} is possible at your level)"
            )
        else:
            reasons.append("Every mod with a known tier is the best one possible at your level")
    # PoB2 does not count flasks and charms as always on, so "no change" says nothing about them
    if impact == [] and str(entry.get("type")) not in _MAX_MODS:
        reasons.append("PoB2 sees no change to DPS, defences or resistances without it")
        if rating in ("Excellent", "Good"):
            rating = "OK"
    result.update(rating=rating, reasons=reasons)
    return result


def rate_equipped_items(audit: dict[str, Any]) -> dict[str, Any]:
    """Turn a ``pob_engine.audit_items`` result into one rating per paperdoll slot."""
    base = audit.get("base") or {}
    level = int(audit.get("level") or 1)
    dps_stat = str(audit.get("dps_stat") or "CombinedDPS")
    items = [rate_item(s, base, level, dps_stat) for s in audit.get("slots") or []]
    return {"level": level, "items": [i for i in items if i["slot"]]}
