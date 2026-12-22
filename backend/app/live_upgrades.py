"""Evaluate real live PoE 2 trade listings through headless LuaJIT PoB2 (opt-in).

Reuses ``trade_price``'s exact opt-in switch (``TRADE_PRICE_CHECK_ENABLED`` / Settings),
shared rate-limit guard, and Cloudflare backoff. Never sends anything when live price
checking is off.

Instead of splurging a player's entire currency budget on one item, computes a smart
per-slot cap (default 40% of ``total_budget``, tunable via ``max_per_item``), enforces
deterministic Spirit/Resistance constraints from ``pob_engine.audit_items``, and generates
PoB2's exact ``TradeQueryGenerator`` weighted query. The trade site refuses every weighted-sum
search without a login, so the player gets that query as a link and the live lookup turns it into
"at least N of the mods PoB2 values most" searches. It fetches up to 20 listings,
scores every real listing with ``pob_engine.compare_item``, never picks one that breaks
Spirit/Res/Attributes, and returns the #1 winning item with its exact price, PoB2 delta, gain-per-currency,
and compact 1-item ``H4sI...`` buy link matching desktop PoB2 Trader.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import json
import math
import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from app.item_compare import POB_TO_PAPERDOLL_ALL_SETS
from app.item_upgrades import MIN_GAIN, RESIST_CAP, find_upgrades, res_ignored, score, trade_spec, wearable_mods
from app.pob_engine import pob_engine
from app.tools import trade_price
from app.tools.trade import (
    HEADERS,
    TRADE_SEARCH_URL,
    build_trade_query,
    encode_pob_trade_url,
    item_class,
    load_trade_data,
    resolve_stat,
)

_PAPERDOLL_TO_POB = {v.lower(): k for k, v in POB_TO_PAPERDOLL_ALL_SETS.items()}
_SLOT_ALIASES = {
    "weapon1": "Weapon 1",
    "weapon 1": "Weapon 1",
    "mainhand": "Weapon 1",
    "main hand": "Weapon 1",
    "crossbow": "Weapon 1",
    "bow": "Weapon 1",
    "weapon2": "Weapon 2",
    "weapon 2": "Weapon 2",
    "offhand": "Weapon 2",
    "off hand": "Weapon 2",
    "off-hand": "Weapon 2",
    "main-hand": "Weapon 1",
    "shield": "Weapon 2",
    "quiver": "Weapon 2",
    "helmet": "Helmet",
    "helm": "Helmet",
    "body": "Body Armour",
    "chest": "Body Armour",
    "bodyarmour": "Body Armour",
    "body armour": "Body Armour",
    "gloves": "Gloves",
    "boots": "Boots",
    "amulet": "Amulet",
    "ring1": "Ring 1",
    "leftring": "Ring 1",
    "ring 1": "Ring 1",
    "ring2": "Ring 2",
    "rightring": "Ring 2",
    "ring 2": "Ring 2",
    "belt": "Belt",
}
_STAT_WEIGHT_ALIASES = {
    "hitdps": "TotalDPS",
    "totaldps": "TotalDPS",
    "dps": "CombinedDPS",
    "combineddps": "CombinedDPS",
    "fulldps": "FullDPS",
    "ehp": "TotalEHP",
    "totalehp": "TotalEHP",
    "life": "Life",
    "es": "EnergyShield",
    "energyshield": "EnergyShield",
    "mana": "Mana",
    "spirit": "Spirit",
    "armour": "Armour",
    "evasion": "Evasion",
    "fireres": "FireResist",
    "fireresist": "FireResist",
    "coldres": "ColdResist",
    "coldresist": "ColdResist",
    "lightningres": "LightningResist",
    "lightningresist": "LightningResist",
    "chaosres": "ChaosResist",
    "chaosresist": "ChaosResist",
    "movespeed": "MovementSpeedMod",
    "movementspeed": "MovementSpeedMod",
}

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_STAT_PREFIX_RE = re.compile(r"^(pseudo|explicit|implicit|fractured|crafted|enchant|rune|augment|desecrated|sanctum|skill):(.+)$", re.I)

_SKILL_LEVEL_RE = re.compile(r"^\+(\d+) to Level of all .*Skills$", re.I)
# The trade site marks up game terms: "[Resistances|Fire Resistance]", "[Armour]"
_MARKUP_RE = re.compile(r"\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]")

# Stat filters in one live search. Measured without a login on 2026-12-22: 10 are accepted, 15 are
# "too complex", and a weighted-sum group is refused even with a single filter.
LIVE_MAX_FILTERS = 9
_LIVE_MIN_FILTERS = 3
# The rate guard's share is 2 searches per 10 seconds, so one lookup must get by with that
_LIVE_SEARCHES = 2
# Mods worth less than this share of the best one only dilute the search
_LIVE_MIN_SHARE = 0.05
# A second lookup right after the first one waits out the rate guard's short window (10 seconds)
# instead of failing; anything longer is reported to the player
_MAX_RATE_WAIT_SECONDS = 15.0
# Listings this close to the biggest gain count as equally good: the cheaper one wins
_NEAR_BEST_SHARE = 0.9
_RATES_TIMEOUT_SECONDS = 8.0
_RATES_RETRY_SECONDS = 300.0

DEFAULT_PER_SLOT_SHARE = 0.40
DEFAULT_MAX_CANDIDATES = 20
MAX_ALLOWED_CANDIDATES = 20

_RARITY_LABELS = {
    0: "NORMAL",
    1: "MAGIC",
    2: "RARE",
    3: "UNIQUE",
}


def resolve_pob_slot(slot: str | None) -> str:
    raw = (slot or "").strip()
    if not raw:
        return "Weapon 1"
    key = raw.lower()
    return _SLOT_ALIASES.get(key) or _PAPERDOLL_TO_POB.get(key) or raw


def active_weapon_slot(audit: dict[str, Any] | None, pob_slot: str) -> str:
    """``pob_slot`` under the name PoB2 uses for the weapon set the build is calculated with.

    A character on weapon set 2 has its bow in "Weapon 1 Swap", and PoB2 only compares items there.
    """
    if pob_slot not in ("Weapon 1", "Weapon 2"):
        return pob_slot
    for entry in (audit or {}).get("slots") or []:
        # The audit lists the weapons of the active set only
        in_use = re.fullmatch(r"Weapon \d( Swap| Set 3)?", str(entry.get("slot") or ""))
        if in_use:
            return pob_slot + (in_use.group(1) or "")
    return pob_slot


def parse_stat_weights(raw: str | list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Parse ``"TotalDPS:1.0,TotalEHP:0.4"`` into PoB2 ``TradeQueryGenerator`` ``statWeights``."""
    if isinstance(raw, list):
        out = []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("stat"):
                stat_name = _STAT_WEIGHT_ALIASES.get(str(entry["stat"]).lower().replace(" ", ""), str(entry["stat"]))
                raw_mult = entry.get("weightMult")
                try:
                    mult = 1.0 if raw_mult is None else float(raw_mult)
                except (TypeError, ValueError):
                    mult = 1.0
                # Same rule as the text form: zero / negative / non-finite weights are dropped, not
                # silently turned into 1.0 (which would weight a stat the player switched off).
                # Unlike trade2 stat weights in tools/trade.py (where a negative weight penalizes a
                # mod), these weight PoB2 output stats like TotalDPS, so a negative one would invert
                # the ranking instead of penalizing anything.
                if math.isfinite(mult) and mult > 0:
                    out.append({"stat": stat_name, "weightMult": mult})
        return out or [{"stat": "TotalDPS", "weightMult": 1.0}]
    text = str(raw or "").strip()
    if not text:
        return [{"stat": "TotalDPS", "weightMult": 1.0}]
    parsed: list[dict[str, Any]] = []
    for part in text.split(","):
        name, _, val_str = part.partition(":")
        name = name.strip()
        if not name:
            continue
        stat_key = _STAT_WEIGHT_ALIASES.get(name.lower().replace(" ", ""), name)
        try:
            mult = float(val_str.strip()) if val_str.strip() else 1.0
        except ValueError:
            mult = 1.0
        if math.isfinite(mult) and mult > 0:
            parsed.append({"stat": stat_key, "weightMult": mult})
    return parsed or [{"stat": "TotalDPS", "weightMult": 1.0}]


def _idle_skill_levels(build_xml: str, audit: dict[str, Any] | None, pob_slot: str) -> set[str]:
    """The "+N to Level of all ... Skills" lines in ``pob_slot`` that add no damage to this build.

    PoB2 calculates the item once more without each line. A line it cannot judge is not in the set.
    """
    entry = next((s for s in (audit or {}).get("slots") or [] if s.get("slot") == pob_slot), None) or {}
    levels, lines = list(entry.get("skill_levels") or []), list(entry.get("explicits") or [])
    if not levels or not lines:
        return set()

    def template(line: str) -> str:
        # The shown line can have a catalyst's extra level: compare without the number
        return _NUMBER_RE.sub("#", str(line)).strip().lower()

    variants = [lines] + [[ln for ln in lines if template(ln) != template(level)] for level in levels]
    results = pob_engine.try_mods(build_xml, pob_slot, variants)
    if not results or not results[0]:
        return set()
    dps_stat = str((audit or {}).get("dps_stat") or "CombinedDPS")
    full = float(results[0].get(dps_stat) or 0)
    return {
        level
        for level, variant, without in zip(levels, variants[1:], results[1:])
        if full > 0 and without and len(variant) < len(lines) and float(without.get(dps_stat) or 0) >= full * 0.9995
    }


def compute_slot_constraints(
    audit: dict[str, Any] | None, pob_slot: str, *, idle_levels: set[str] | None = None
) -> list[dict[str, Any]]:
    """Deterministically derive Spirit, skill level, elemental resistance & attribute floors when replacing ``pob_slot``.

    ``idle_levels``: skill level lines that do nothing for this build (see ``_idle_skill_levels``).
    """
    if not isinstance(audit, dict):
        return []
    base = audit.get("base") or {}
    entry = next((s for s in (audit.get("slots") or []) if s.get("slot") == pob_slot), None)
    if not entry or not isinstance(entry.get("without"), dict):
        return []
    without = entry["without"]
    constraints: list[dict[str, Any]] = []

    base_spirit = float(base.get("Spirit") or 0)
    without_spirit = float(without.get("Spirit") or 0)
    lost_spirit = round(base_spirit - without_spirit)
    base_unres = base.get("SpiritUnreserved")
    without_unres = without.get("SpiritUnreserved")
    spirit_at_risk = (
        (isinstance(base_unres, (int, float)) and base_unres <= 0)
        or (isinstance(without_unres, (int, float)) and without_unres < 0)
    )
    if lost_spirit >= 10 and spirit_at_risk:
        constraints.append(
            {
                "text": f"+{lost_spirit} to Spirit",
                "stat_type": None,
                "min": lost_spirit,
                "reason": f"Keep current Spirit (+{lost_spirit})",
            }
        )

    # "+N to Level of all ... Skills" carries most of a skill build's damage: an item without it, or
    # with fewer levels, can still reach the weighted sum on paper through many small mods
    dps_stat = str(audit.get("dps_stat") or "CombinedDPS")
    if float(without.get(dps_stat) or 0) < float(base.get(dps_stat) or 0):
        for line in entry.get("skill_levels") or []:
            if line in (idle_levels or ()):
                continue
            levels = _SKILL_LEVEL_RE.match(str(line).strip())
            if levels:
                constraints.append(
                    {
                        "text": str(line).strip(),
                        "stat_type": None,
                        "min": int(levels.group(1)),
                        "reason": f"Keep {str(line).strip()}",
                    }
                )

    for key, label in (("FireResist", "Fire"), ("ColdResist", "Cold"), ("LightningResist", "Lightning")):
        if res_ignored(without, key):
            continue
        base_res = float(base.get(key) or 0)
        without_res = float(without.get(key) or 0)
        if base_res >= RESIST_CAP and without_res < RESIST_CAP:
            need = int(math.ceil(RESIST_CAP - without_res))
            if need > 0:
                constraints.append(
                    {
                        "text": f"+{need}% to {label} Resistance",
                        "stat_type": "pseudo",
                        "min": need,
                        "reason": f"Keep {label} Res capped (drops to {round(without_res)}% without slot)",
                    }
                )

    # Without it the few listings that get checked are mostly items the character could not wear
    for key, label in (("Str", "Strength"), ("Dex", "Dexterity"), ("Int", "Intelligence")):
        required = float(without.get(f"Req{key}") or 0)
        need = int(math.ceil(required - float(without.get(key) or 0)))
        if need > 0 and float(base.get(key) or 0) >= float(base.get(f"Req{key}") or 0):
            constraints.append(
                {
                    "text": f"+{need} total to {label}",
                    "stat_type": "pseudo",
                    "min": need,
                    "reason": f"Keep {label} for your gear and gems (+{need} of {round(required)} required)",
                }
            )
    return constraints


def _resolve_required_stats(
    req_items: list[dict[str, Any] | str],
    stats_data: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Resolve required stat specs into (single_id_and_mods, twin_count_groups, applied_labels).

    Twin stat IDs (like PoE 2's ``# to Spirit`` returning 2 explicit IDs) MUST be placed in a
    ``count (min: 1)`` group rather than an ``and`` group, which would match zero items.
    """
    required_mods: list[dict[str, Any]] = []
    count_groups: list[dict[str, Any]] = []
    applied: list[str] = []
    seen_groups: set[tuple[str, ...]] = set()

    for item in req_items:
        if isinstance(item, dict):
            raw_text = str(item.get("text") or "").strip()
            stat_type = item.get("stat_type")
            min_override = item.get("min")
            reason = str(item.get("reason") or raw_text).strip()
        else:
            raw_text = str(item or "").strip()
            stat_type = None
            min_override = None
            reason = raw_text
        if not raw_text:
            continue

        prefix_match = _STAT_PREFIX_RE.match(raw_text)
        if prefix_match and not stat_type:
            stat_type = prefix_match.group(1).lower()
            query_text = prefix_match.group(2).strip()
        else:
            query_text = raw_text

        if min_override is not None:
            min_val: float | int = min_override
        else:
            m = _NUMBER_RE.search(query_text)
            if m:
                parsed_num = float(m.group(0))
                min_val = int(parsed_num) if parsed_num.is_integer() else parsed_num
            else:
                min_val = 1

        resolved = resolve_stat(query_text, stats_data, stat_type=stat_type)
        if "error" in resolved and stat_type == "pseudo":
            resolved = resolve_stat(query_text, stats_data, stat_type=None)
        if "error" in resolved:
            continue

        ids = list(dict.fromkeys(resolved.get("ids") or ([resolved["id"]] if resolved.get("id") else [])))
        if not ids:
            continue
        key = tuple(ids)
        if key in seen_groups:
            continue
        seen_groups.add(key)

        if len(ids) == 1:
            required_mods.append({"tradeId": ids[0], "value": min_val})
        else:
            count_groups.append(
                {
                    "type": "count",
                    "value": {"min": 1},
                    "filters": [{"id": sid, "value": {"min": min_val}} for sid in ids],
                }
            )
        applied.append(reason)

    return required_mods, count_groups, applied


def _default_league_from_data(data: dict[str, Any], requested: str | None = None) -> str:
    if requested and requested.strip():
        return requested.strip()
    leagues = [
        str(lg.get("id") or lg.get("text") or "")
        for lg in (data.get("leagues") or [])
        if isinstance(lg, dict) and (lg.get("id") or lg.get("text"))
    ]
    for lg in leagues:
        low = lg.lower()
        if "hardcore" not in low and "ssf" not in low and "standard" not in low and "solo" not in low:
            return lg
    return leagues[0] if leagues else "Standard"


async def generate_pob_trade_link(
    build_xml: str,
    slot: str,
    *,
    weights: str | list[dict[str, Any]] | None = None,
    max_price: float | None = None,
    currency: str = "divine",
    max_level: int | None = None,
    league: str | None = None,
    include_runes: bool = True,
    include_corrupted: bool = True,
    instant_buyout_only: bool = True,
    required_stats: list[str] | None = None,
    auto_constraints: bool = True,
    audit: dict[str, Any] | None = None,
    weight_relax_factor: float = 1.0,
) -> dict[str, Any]:
    """Generate the EXACT PoB2 ``TradeQueryGenerator`` query + compact gzipped trade2 URL."""
    pob_slot = resolve_pob_slot(slot)
    stat_weights = parse_stat_weights(weights)
    data = await load_trade_data()
    stats_data = data.get("stats") or []

    if audit is None and (auto_constraints or pob_slot.startswith("Weapon")):
        audit = await asyncio.to_thread(pob_engine.audit_items, build_xml)
    pob_slot = active_weapon_slot(audit, pob_slot)

    req_specs: list[dict[str, Any] | str] = []
    if auto_constraints:
        idle_levels = await asyncio.to_thread(_idle_skill_levels, build_xml, audit, pob_slot)
        req_specs.extend(compute_slot_constraints(audit, pob_slot, idle_levels=idle_levels))
    if required_stats:
        req_specs.extend(required_stats)

    required_mods, count_groups, applied_constraints = _resolve_required_stats(req_specs, stats_data)

    tq = await asyncio.to_thread(
        functools.partial(pob_engine.trade_query, build_xml, pob_slot),
        stat_weights=stat_weights,
        max_price=max_price,
        max_price_type=currency or "divine",
        max_level=max_level,
        include_runes=include_runes,
        include_corrupted=include_corrupted,
        trade_type_index=1 if instant_buyout_only else 2,
        required_mods=required_mods or None,
    )
    if not tq or not tq.get("ok") or not isinstance(tq.get("query"), dict):
        return {
            "ok": False,
            "error": (tq or {}).get("error") or "pob_trade_query_failed",
            "slot": pob_slot,
        }
    query_table = tq["query"]
    if count_groups:
        query_table.setdefault("stats", []).extend(count_groups)
    # Normalize bare boolean misc_filters (PoB2 writes "mirrored": false, while
    # GGG's trade2 REST POST endpoint expects {"option": "false"}).
    misc_filters = (query_table.get("filters") or {}).get("misc_filters")
    if isinstance(misc_filters, dict) and isinstance(misc_filters.get("filters"), dict):
        mf = misc_filters["filters"]
        for key in ("mirrored", "corrupted"):
            if isinstance(mf.get(key), bool):
                mf[key] = {"option": "true" if mf[key] else "false"}
    # Keep the link short (drops empty groups & lowest-weight tail; never drops Spirit/Res constraints).
    # The trade site only runs a weighted sum for a logged-in player, however few filters it has.
    query_table = _trim_query_complexity(query_table, max_total_filters=16)
    base_min_weight = tq.get("min_weight")
    relax = max(0.75, min(1.0, float(weight_relax_factor or 1.0)))
    effective_min_weight = base_min_weight
    if relax < 1.0 and isinstance(base_min_weight, (int, float)) and base_min_weight > 0:
        stats_list = query_table.get("stats")
        if isinstance(stats_list, list) and stats_list and isinstance(stats_list[0], dict):
            val_obj = stats_list[0].get("value")
            if isinstance(val_obj, dict) and isinstance(val_obj.get("min"), (int, float)):
                effective_min_weight = round(float(val_obj["min"]) * relax, 4)
                val_obj["min"] = effective_min_weight
    resolved_league = _default_league_from_data(data, league)
    url = encode_pob_trade_url(resolved_league, query_table)
    return {
        "ok": True,
        "source": "pob2_trade_query_generator",
        "slot": pob_slot,
        "league": resolved_league,
        "stat_weights": stat_weights,
        "stat_count": tq.get("stat_count", 0),
        "min_weight": effective_min_weight,
        "base_min_weight": base_min_weight,
        "weight_relax_factor": relax,
        "max_price": max_price,
        "currency": currency if max_price else None,
        "status": (query_table.get("status") or {}).get("option"),
        "applied_constraints": applied_constraints,
        "sort_hint": _SORT_HINT,
        "paste_tip": _PASTE_TIP,
        "url": url,
        "query": {"query": query_table, "sort": {"statgroup.0": "desc"}},
    }


def _plain_text(value: Any) -> str:
    """Trade-site text without its markup: ``+30% to [Resistances|Fire Resistance]`` -> ``+30% to Fire Resistance``."""
    return _MARKUP_RE.sub(r"\1", str(value or "")).strip()


def _mod_text(mod: Any) -> str:
    """The line(s) of one listing mod: ``{"description": ...}`` today, a bare string in older responses."""
    return _plain_text(mod.get("description") if isinstance(mod, dict) else mod)


def listing_to_item_text(entry: dict[str, Any]) -> str:
    """Convert one trade2 ``/fetch`` result entry into canonical PoE 2 clipboard item text."""
    item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
    rarity = str(item.get("rarity") or "").upper() or _RARITY_LABELS.get(item.get("frameType", 2), "RARE")
    name = str(item.get("name") or "").strip()
    base_type = str(item.get("baseType") or item.get("typeLine") or "").strip()

    lines: list[str] = [f"Rarity: {rarity}"]
    if name:
        lines.append(name)
    if base_type and base_type != name:
        lines.append(base_type)

    props = item.get("properties") if isinstance(item.get("properties"), list) else []
    prop_lines: list[str] = []
    for prop in props:
        if not isinstance(prop, dict):
            continue
        pname = _plain_text(prop.get("name"))
        vals = prop.get("values") if isinstance(prop.get("values"), list) else []
        if not pname:
            continue
        if vals and isinstance(vals[0], list) and vals[0]:
            rendered = ", ".join(_plain_text(v[0]) for v in vals if isinstance(v, list) and v)
            prop_lines.append(f"{pname}: {rendered}")
        else:
            prop_lines.append(pname)
    if prop_lines:
        lines.append("--------")
        lines.extend(prop_lines)

    if item.get("ilvl"):
        lines.append("--------")
        lines.append(f"Item Level: {item['ilvl']}")

    for mod_key in ("implicitMods", "enchantMods", "runeMods", "explicitMods", "desecratedMods", "fracturedMods"):
        mods = item.get(mod_key)
        if isinstance(mods, list) and mods:
            lines.append("--------")
            for mod in mods:
                for text in _mod_text(mod).splitlines():
                    suffix = " (implicit)" if mod_key == "implicitMods" else " (rune)" if mod_key == "runeMods" else ""
                    lines.append(f"{text}{suffix}")

    if item.get("corrupted"):
        lines.append("--------")
        lines.append("Corrupted")
    return "\n".join(lines)


def _extract_price(entry: dict[str, Any]) -> tuple[float | None, str]:
    listing = entry.get("listing") if isinstance(entry.get("listing"), dict) else {}
    price = listing.get("price") if isinstance(listing.get("price"), dict) else {}
    amt = price.get("amount")
    cur = str(price.get("currency") or "").strip().lower()
    try:
        return (float(amt), cur) if amt is not None else (None, cur)
    except (TypeError, ValueError):
        return None, cur


def _price_in_budget_currency(amount: float | None, currency: str, budget_currency: str) -> float | None:
    """Express a listing price in the budget currency (None when no exchange rate is cached)."""
    if amount is None or amount <= 0:
        return None
    if currency == budget_currency:
        return amount
    try:
        from app.economy_cache import economy_cache

        return economy_cache.convert(amount, currency, budget_currency)
    except Exception:  # noqa: BLE001 - ranking must not fail on a missing or broken price cache
        return None


def _extract_listing_mods(entry: dict[str, Any], limit: int = 8) -> list[str]:
    item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
    mods: list[str] = []
    for mod_key in ("implicitMods", "enchantMods", "explicitMods", "fracturedMods", "desecratedMods"):
        vals = item.get(mod_key)
        if isinstance(vals, list):
            for m in vals:
                text = _mod_text(m)
                if text:
                    mods.append(text)
    return mods[:limit]


_SORT_HINT = (
    "Log in on the trade site first: it refuses Weighted Sum searches without a login. "
    "On the trade page, click 'Sum' at the bottom to sort by highest Weighted Sum."
)
_PASTE_TIP = "PoE's Copy Item text doesn't include price — add the price (e.g. '4 div') next to each pasted item so I can compare value per divine."


def _trim_query_complexity(query_table: dict[str, Any], *, max_total_filters: int = 16) -> dict[str, Any]:
    """Shorten a PoB2 weighted query for the player's own browser.

    Drops empty and/not groups and trims only the lowest-weight tail from stats[0],
    while preserving 100% of required Spirit/Res constraint groups intact.
    """
    trimmed = copy.deepcopy(query_table)
    stats = trimmed.get("stats")
    if not isinstance(stats, list) or not stats:
        return trimmed
    cleaned: list[dict[str, Any]] = []
    for grp in stats:
        if not isinstance(grp, dict):
            continue
        filters = grp.get("filters")
        if grp.get("type") in ("and", "not") and not filters:
            continue
        cleaned.append(grp)
    extra_count = sum(
        len(g.get("filters") or [])
        for g in cleaned
        if g.get("type") != "weight"
    )
    weight_budget = max(8, max_total_filters - extra_count)
    for grp in cleaned:
        if grp.get("type") == "weight" and isinstance(grp.get("filters"), list):
            if len(grp["filters"]) > weight_budget:
                grp["filters"] = sorted(
                    grp["filters"],
                    key=lambda f: abs(float(((f.get("value") or {}).get("weight")) or 0.0)),
                    reverse=True,
                )[:weight_budget]
    trimmed["stats"] = cleaned
    return trimmed


async def _typical_rolls(audit: dict[str, Any], pob_slot: str, category: str | None) -> dict[str, float]:
    """Trade stat id -> lowest roll of a good, findable tier of that mod on the item in ``pob_slot``."""
    entry = next((s for s in audit.get("slots") or [] if s.get("slot") == pob_slot), None)
    if not entry or not entry.get("mods"):
        return {}
    data = await load_trade_data()
    level = int(audit.get("level") or 1)
    searched_class = item_class(category, None, data.get("items") or [])
    rolls: dict[str, float] = {}
    # Pure mods first: a hybrid holds a smaller roll of the same stat
    for mod in sorted(wearable_mods(list(entry.get("mods") or []), level, 2), key=lambda m: len(m["lines"])):
        for stat in trade_spec(str(entry.get("type") or ""), [mod], level)["stats"]:
            hit = resolve_stat(stat["text"], data.get("stats") or [], item_class=searched_class)
            number = _NUMBER_RE.search(stat["text"])
            if "error" in hit or not number:
                continue
            roll = float(stat.get("min") or number.group(0))
            for sid in hit.get("ids") or [hit["id"]]:
                rolls.setdefault(sid, roll)
    return rolls


def _live_mod_filters(
    query_table: dict[str, Any], rolls: dict[str, float], *, relax: float = 1.0
) -> list[dict[str, Any]]:
    """The mods a live search asks for: those of the weighted query that add most at a typical roll.

    Without any known roll (an empty slot) it asks for the mods with the biggest weights at any roll.
    """
    groups = [g for g in query_table.get("stats") or [] if isinstance(g, dict)]
    required = {f.get("id") for g in groups if g.get("type") != "weight" for f in g.get("filters") or []}
    room = max(_LIVE_MIN_FILTERS, LIVE_MAX_FILTERS - len(required))
    worth: list[tuple[float, float, str]] = []
    for group in groups:
        for f in (group.get("filters") or []) if group.get("type") == "weight" else []:
            weight = float((f.get("value") or {}).get("weight") or 0)
            if weight > 0 and f.get("id") not in required:
                worth.append((weight * rolls.get(f["id"], 0.0), weight, f["id"]))
    known = sorted((w for w in worth if w[0] > 0), key=lambda w: -w[0])
    if not known:
        return [{"id": sid} for _, _, sid in sorted(worth, key=lambda w: -w[1])[:room]]
    return [
        {"id": sid, "value": {"min": math.floor(rolls[sid] * relax * 100) / 100}}
        for value, _, sid in known[:room]
        if value >= known[0][0] * _LIVE_MIN_SHARE
    ]


def _live_search_body(
    query_table: dict[str, Any], mods: list[dict[str, Any]], need: int, order: str = "asc"
) -> dict[str, Any]:
    """The weighted query as a search the site runs without a login: at least ``need`` of ``mods``, by price."""
    query = copy.deepcopy(query_table)
    stats = [g for g in query.get("stats") or [] if g.get("type") != "weight" and g.get("filters")]
    if mods and need > 0:
        stats.insert(0, {"type": "count", "value": {"min": need}, "filters": copy.deepcopy(mods)})
    query["stats"] = stats
    return {"query": query, "sort": {"price": order}}


def _live_searches(mod_count: int) -> list[tuple[int, str]]:
    """(How many of the mods to ask for, price order) of each search, strictest first.

    The first search leaves one mod open: listings with every wanted mod are rare, and a search
    spent on finding none is half of what a lookup may send.
    """
    first = max(1, min(mod_count, 4) - 1) if mod_count else 0
    return [(need, "asc") for need in range(first, max(0, first - _LIVE_SEARCHES), -1)] or [(0, "asc")]


def _exact_mod_filters(item: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    """Stat filters that only this item's rolls match, from the stat ids the listing carries."""
    values: dict[str, list[float]] = {}
    for mod in item.get("explicitMods") or []:
        stat_id = str(mod.get("hash") or "") if isinstance(mod, dict) else ""
        if stat_id.startswith("stat.explicit."):
            text = _mod_text(mod)
            numbers = [float(n) for n in _NUMBER_RE.findall(text)]
            # "Adds 3 to 7" is searched by its average and "reduced" by a negative value: leave those out
            usable = len(numbers) == 1 and not re.search(r"\b(reduced|less)\b", text)
            values.setdefault(stat_id.removeprefix("stat."), []).extend(numbers if usable else [0.0, 0.0])
    # A stat the item has twice is searched by its total, which the text does not show
    exact = [(sid, nums[0]) for sid, nums in values.items() if len(nums) == 1]
    return [{"id": sid, "value": {"min": n, "max": n}} for sid, n in exact[:limit]]


def _direct_item_url(
    league: str,
    entry: dict[str, Any],
    category: str | None,
    query_table: dict[str, Any] | None = None,
) -> str:
    """Build a compact 1-item trade2 URL: exact seller, exact price, base type and a few exact rolls.

    The rolls tell it apart from the seller's other items at that price. Without a weighted sum the
    search also opens for a player who is not logged in on the trade site.
    """
    item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
    listing = entry.get("listing") if isinstance(entry.get("listing"), dict) else {}
    account = str((listing.get("account") or {}).get("name") or "").strip()
    amount, currency = _extract_price(entry)

    if isinstance(query_table, dict):
        exact_query = copy.deepcopy(query_table)
        rolls = _exact_mod_filters(item)
        exact_query["stats"] = [{"type": "and", "filters": rolls}] if rolls else []
        if item.get("baseType"):
            exact_query["type"] = str(item["baseType"])
        filters = exact_query.setdefault("filters", {})
        trade_filters = filters.setdefault("trade_filters", {}).setdefault("filters", {})
        if account:
            trade_filters["account"] = {"input": account}
        if amount is not None and currency:
            trade_filters["price"] = {"min": amount, "max": amount, "option": currency}
        return encode_pob_trade_url(league, exact_query)

    query: dict[str, Any] = {"status": {"option": "any"}, "filters": {}}
    if item.get("name"):
        query["name"] = str(item["name"])
    if item.get("typeLine") and not item.get("name"):
        query["type"] = str(item["typeLine"])
    if category:
        query["filters"]["type_filters"] = {"filters": {"category": {"option": category}}}
    trade_filters: dict[str, Any] = {}
    if account:
        trade_filters["account"] = {"input": account}
    if amount is not None and currency:
        trade_filters["price"] = {"min": amount, "max": amount, "option": currency}
    if trade_filters:
        query["filters"]["trade_filters"] = {"filters": trade_filters}
    if not query["filters"]:
        del query["filters"]
    payload = {"query": query, "sort": {"price": "asc"}}
    return TRADE_SEARCH_URL.format(league=quote(league, safe="")) + "?q=" + quote(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    )


def _extract_res_cap_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    breaks: list[str] = []
    for key, label in (("FireResist", "Fire"), ("ColdResist", "Cold"), ("LightningResist", "Lightning")):
        b_val = round(float(before.get(key) or 0))
        a_val = round(float(after.get(key) or 0))
        if a_val < RESIST_CAP and a_val < b_val and not res_ignored(after, key):
            breaks.append(f"{label} Res drops below cap: {b_val}% -> {a_val}%")
    return breaks


def _extract_spirit_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    b_unres = before.get("SpiritUnreserved")
    a_unres = after.get("SpiritUnreserved")
    if isinstance(b_unres, (int, float)) and isinstance(a_unres, (int, float)):
        floor = min(0.0, float(b_unres))
        if float(a_unres) < floor:
            return [f"Spirit drops further: {round(b_unres)} -> {round(a_unres)} unreserved"]
    return []


def _extract_attr_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Attribute requirements the swap leaves unmet; a shortage the build already has only counts when it grows."""
    breaks: list[str] = []
    for val_key, req_key, label in (("Str", "ReqStr", "Str"), ("Dex", "ReqDex", "Dex"), ("Int", "ReqInt", "Int")):
        val = after.get(val_key)
        req = after.get(req_key)
        if not isinstance(val, (int, float)) or not isinstance(req, (int, float)):
            continue
        short_before = max(0.0, float(before.get(req_key) or 0) - float(before.get(val_key) or 0))
        if req - val > short_before:
            breaks.append(f"Short on {label}: {round(val)} / {round(req)} required")
    return breaks


_rates_failed_at = -math.inf


async def _refresh_exchange_rates(listings: list[dict[str, Any]], budget_currency: str, league: str) -> bool:
    """Get exchange rates when a listing has another currency than the budget and the cached ones do not fit.

    False when the cached rates are another league's: a divine is worth 300 exalted in one and 14 in
    the next. Best effort: without rates the ranking still works, other currencies stay unconverted.
    """
    global _rates_failed_at
    from app.economy_cache import economy_cache

    if all(_extract_price(entry)[1] in ("", budget_currency) for entry in listings):
        return True
    same_league = economy_cache.league == league
    if same_league and not economy_cache.is_stale or time.monotonic() - _rates_failed_at < _RATES_RETRY_SECONDS:
        return same_league
    try:
        ok, _ = await asyncio.wait_for(economy_cache.refresh(league=league), _RATES_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - a missing price source must not cost the player the lookup
        ok = False
    if not ok:
        _rates_failed_at = time.monotonic()
    return ok or same_league


async def _wait_for_rate_limit(guard: Any, fetches: int) -> None:
    """Sit out a short pause of the rate guard before a lookup.

    It sleeps without holding the locks and gives up on a longer pause; the lookup reports that one.
    """
    left = _MAX_RATE_WAIT_SECONDS
    while True:
        async with trade_price._lock, trade_price._process_lock(guard):
            guard.load()
            wait = max(guard.wait_needed("search", _LIVE_SEARCHES), guard.wait_needed("fetch", fetches))
        if not 0 < wait <= left:
            return
        await asyncio.sleep(wait + 0.05)
        left -= wait + 0.05


def _rank_listings(evaluated: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(winner, up to 3 runner-ups) of the listings PoB2 calls an upgrade.

    The biggest gain wins, not the best gain per currency: that is always some nearly free item that
    changes nothing. Of listings about as good as the biggest one the cheapest wins. The best value
    comes right behind it (``best_value``). An item that breaks a cap or requirement never wins; it is
    listed last, with its ``*_breaks``.
    """
    upgrades = [r for r in evaluated if r["gain"] > 0]
    clean = [r for r in upgrades if not r["has_break"]]
    worthwhile = [r for r in clean if not r["marginal_warning"]] or clean

    def price(row: dict[str, Any]) -> float:
        amount = row["price_amount"] if row["price_in_budget_currency"] is None else row["price_in_budget_currency"]
        # No exchange rate: the price cannot be compared
        return math.inf if row["gain_per_unit"] is None or amount is None else float(amount)

    winner: dict[str, Any] | None = None
    ranked: list[dict[str, Any]] = []
    if worthwhile:
        enough = max(r["gain"] for r in worthwhile) * _NEAR_BEST_SHARE
        winner = min(
            (r for r in worthwhile if r["gain"] >= enough),
            key=lambda r: (not r["helps_spirit_deficit"], price(r), -r["gain"]),
        )
        value = max(worthwhile, key=lambda r: -math.inf if r["gain_per_unit"] is None else r["gain_per_unit"])
        if value is not winner and value["gain_per_unit"] is not None:
            value["best_value"] = True
            ranked.append(value)
    rest = [r for r in upgrades if r is not winner and not any(r is x for x in ranked)]
    rest.sort(key=lambda r: (r["has_break"], bool(r["marginal_warning"]), -r["gain"], price(r)))
    return winner, (ranked + rest)[:3]


async def find_best_live_upgrades(
    build_xml: str,
    *,
    total_budget: float,
    currency: str = "divine",
    slot: str | None = None,
    weights: str | list[dict[str, Any]] | None = None,
    max_per_item: float | None = None,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    league: str | None = None,
    instant_buyout_only: bool = True,
    required_stats: list[str] | None = None,
    auto_constraints: bool = True,
    guide_slot: dict[str, Any] | None = None,
    weight_relax_factor: float = 1.0,
) -> dict[str, Any]:
    """Fetch real PoB2-weighted trade2 listings and rank them in headless PoB2 by gain per currency."""
    if not trade_price.price_check_enabled():
        return {
            "error": "price_check_disabled",
            "message": trade_price.DISABLED_MESSAGE,
        }
    try:
        total_budget = float(total_budget)
    except (TypeError, ValueError):
        total_budget = 0.0
    if not math.isfinite(total_budget) or total_budget <= 0:
        return {"error": "invalid_budget", "message": "Provide a positive total_budget (e.g. 22)."}

    custom_cap = (
        max_per_item is not None
        and isinstance(max_per_item, (int, float))
        and math.isfinite(float(max_per_item))
        and max_per_item > 0
    )
    # A per-item cap above the whole budget is meaningless: never let one slot exceed it.
    per_slot_cap = (
        round(min(float(max_per_item), total_budget), 2)
        if custom_cap
        else round(total_budget * DEFAULT_PER_SLOT_SHARE, 2)
    )
    budget_currency = (currency or "divine").strip().lower()
    cand_limit = max(1, min(int(max_candidates or DEFAULT_MAX_CANDIDATES), MAX_ALLOWED_CANDIDATES))

    # Every PoB2 call below is a blocking LuaJIT round-trip; run them in worker threads so one
    # live lookup (up to 20 compare_item calls) never freezes chat streaming or other requests.
    audit = await asyncio.to_thread(pob_engine.audit_items, build_xml)
    if not audit:
        return {"error": "pob_audit_failed", "message": "PoB2 could not audit the items of this build."}
    base = audit.get("base") or {}
    dps_stat = str(audit.get("dps_stat") or "CombinedDPS")

    if not weights:
        # Search for what the listings are ranked by (see ``score``): damage and effective HP alike.
        # Without damage in PoB2 a DPS weight would only add noise.
        weights = "TotalDPS:1.0,TotalEHP:1.0" if float(base.get(dps_stat) or 0) else "TotalEHP:1.0"

    target: dict[str, Any] | None = None
    found = await asyncio.to_thread(find_upgrades, audit, functools.partial(pob_engine.try_mods, build_xml), None)
    if slot:
        resolved_slot = active_weapon_slot(audit, resolve_pob_slot(slot))
        target = next((u for u in found if u.get("pob_slot") == resolved_slot), None)
        if not target:
            target = {
                "slot": POB_TO_PAPERDOLL_ALL_SETS.get(resolved_slot, resolved_slot),
                "pob_slot": resolved_slot,
                "current": "",
            }
    else:
        if not found:
            return {"error": "no_upgrades_found", "message": "PoB2 found no worthwhile upgrade targets."}
        target = found[0]

    # Prefer PoB2's exact TradeQueryGenerator (30+ weighted stat IDs + minWeight cutoff + auto constraints).
    pob_tq = await generate_pob_trade_link(
        build_xml,
        target["pob_slot"],
        weights=weights,
        max_price=per_slot_cap,
        currency=budget_currency,
        league=league,
        instant_buyout_only=instant_buyout_only,
        required_stats=required_stats,
        auto_constraints=auto_constraints,
        audit=audit,
        weight_relax_factor=weight_relax_factor,
    )
    applied_constraints: list[str] = []
    if pob_tq.get("ok"):
        link = {
            "url": pob_tq["url"],
            "league": pob_tq["league"],
            "query": pob_tq["query"],
            "warnings": [],
        }
        query_source = "pob2_trade_query_generator"
        min_weight = pob_tq.get("min_weight")
        applied_constraints = list(pob_tq.get("applied_constraints") or [])
    else:
        if not target.get("weighted_trade_spec"):
            return {
                "error": "pob_trade_query_failed",
                "message": str(pob_tq.get("error") or "Could not generate PoB2 trade query."),
            }
        spec = dict(target["weighted_trade_spec"])
        spec["max_price"] = per_slot_cap
        spec["price_currency"] = budget_currency
        if league:
            spec["league"] = league
        data = await load_trade_data()
        link = build_trade_query(spec, data)
        query_source = "python_weighted_fallback"
        min_weight = None
        if link.get("unresolved"):
            return {
                "error": "unresolved_trade_filters",
                "slot": target["slot"],
                "unresolved": link["unresolved"],
                "weighted_trade_url": link.get("url"),
                "message": "Could not map every weighted filter to official trade2 stat IDs; use the search link manually.",
            }

    query_table = (link.get("query") or {}).get("query") if isinstance(link.get("query"), dict) else None
    category_opt = (
        (query_table or {})
        .get("filters", {})
        .get("type_filters", {})
        .get("filters", {})
        .get("category", {})
        .get("option")
    )
    rolls = await _typical_rolls(audit, target["pob_slot"], category_opt)
    live_mods = _live_mod_filters(
        query_table or {}, rolls, relax=max(0.75, min(1.0, float(weight_relax_factor or 1.0)))
    )
    searches = _live_searches(len(live_mods))
    guard = trade_price.GUARD
    listings: list[dict[str, Any]] = []
    live_search_url: str | None = None
    partial = False
    fetches_needed = math.ceil(cand_limit / trade_price.FETCH_BATCH)
    try:
        await _wait_for_rate_limit(guard, fetches_needed)
        async with trade_price._lock, trade_price._process_lock(guard):
            guard.load()
            try:
                wait = max(guard.wait_needed("search", _LIVE_SEARCHES), guard.wait_needed("fetch", fetches_needed))
                if wait > 0:
                    return {
                        "error": "rate_limited",
                        "retry_after_seconds": math.ceil(wait),
                        "weighted_trade_url": link.get("url"),
                        "applied_constraints": applied_constraints,
                        "message": f"Rate limit guard paused live lookup; try again in {trade_price.format_wait(wait)}.",
                    }
                async with httpx.AsyncClient(headers=HEADERS, timeout=trade_price.REQUEST_TIMEOUT_SECONDS) as client:
                    guard.record_check()
                    s_url = trade_price.SEARCH_URL.format(league=quote(link["league"]))
                    # Listing id -> the search it came from (a fetch must name its search)
                    ids: dict[str, str] = {}
                    while searches and len(ids) < cand_limit:
                        wait = guard.wait_needed("search", 1) if live_search_url else 0
                        if wait > 0 and not ids:
                            # Cut short is not the same as "nothing matched"
                            return {
                                "error": "rate_limited",
                                "retry_after_seconds": math.ceil(wait),
                                "weighted_trade_url": link.get("url"),
                                "applied_constraints": applied_constraints,
                                "message": (
                                    "No listing had enough of the wanted mods, and the rate limit guard paused the "
                                    f"wider search; try again in {trade_price.format_wait(wait)}."
                                ),
                            }
                        if wait > 0:
                            partial = True
                            break
                        need, order = searches[0]
                        body = _live_search_body(query_table or {}, live_mods, need, order)
                        srch, err = await trade_price._request(
                            guard, "search", lambda body=body: client.post(s_url, json=body), link
                        )
                        if err:
                            if (
                                "too complex" in str(err.get("detail") or "").lower()
                                and len(live_mods) > _LIVE_MIN_FILTERS
                                and guard.wait_needed("search", 1) <= 0
                            ):
                                # The site lowered its limit: ask for fewer mods
                                live_mods = live_mods[:-_LIVE_MIN_FILTERS]
                                searches = _live_searches(len(live_mods))
                                continue
                            if ids:
                                partial = True
                                break
                            return {
                                **err,
                                "weighted_trade_url": link.get("url"),
                                "sort_hint": _SORT_HINT,
                                "paste_tip": _PASTE_TIP,
                                "applied_constraints": applied_constraints,
                            }
                        searches = searches[1:]
                        query_id = quote(str(srch.get("id", "")))
                        new = [i for i in (srch.get("result") or []) if isinstance(i, str) and i not in ids]
                        if query_id and (new or not live_search_url):
                            live_search_url = f"https://www.pathofexile.com/trade2/search/poe2/{quote(link['league'])}/{query_id}"
                        room = cand_limit - len(ids)
                        if order == "asc" and not ids and len(new) > room > 1:
                            # More matches than PoB2 will check: half bargains, half the dearest in budget
                            room -= room // 2
                            searches.insert(0, (need, "desc"))
                        ids.update({i: query_id for i in new[:room]})
                    if not ids:
                        retry_options: list[dict[str, Any]] = []
                        if instant_buyout_only:
                            retry_options.append(
                                {
                                    "action": "include_whispers",
                                    "label": "Retry incl. whisper trades",
                                    "description": "Same strict weight, Spirit/Res & budget — opt in to normal online listings.",
                                }
                            )
                        if weight_relax_factor >= 0.999 and min_weight:
                            retry_options.append(
                                {
                                    "action": "relax_weights",
                                    "label": "Retry with 10% lower min weight",
                                    "factor": 0.90,
                                    "description": "Keeps Spirit/Res & budget; PoB2 still filters out downgrades.",
                                }
                            )
                        return {
                            "slot": target["slot"],
                            "current": target["current"],
                            "query_source": query_source,
                            "min_weight": min_weight,
                            "weight_relax_factor": weight_relax_factor,
                            "instant_buyout_only": instant_buyout_only,
                            "applied_constraints": applied_constraints,
                            "budget_plan": {
                                "total_budget": total_budget,
                                "per_slot_cap": per_slot_cap,
                                "currency": budget_currency,
                            },
                            "weighted_trade_url": link.get("url"),
                            "guide_slot": guide_slot,
                            "winner": None,
                            "runner_ups": [],
                            "empty_reason": "no_instant_buyout_matches" if instant_buyout_only else "no_matches",
                            "retry_options": retry_options,
                            "message": (
                                f"No strict {'instant-buyout ' if instant_buyout_only else ''}listings matched "
                                f"within {per_slot_cap:g} {budget_currency}."
                            ),
                            "disclosure": trade_price.DISCLOSURE,
                        }
                    batches = [
                        (qid, chunk[start : start + trade_price.FETCH_BATCH])
                        for qid in dict.fromkeys(ids.values())
                        for chunk in [[i for i, q in ids.items() if q == qid]]
                        for start in range(0, len(chunk), trade_price.FETCH_BATCH)
                    ]
                    for number, (query_id, batch_ids) in enumerate(batches):
                        if number > 0 and guard.wait_needed("fetch", 1) > 0:
                            partial = True
                            break
                        f_url = trade_price.FETCH_URL.format(ids=",".join(batch_ids), query_id=query_id)
                        got, err = await trade_price._request(guard, "fetch", lambda url=f_url: client.get(url), link)
                        if err:
                            if listings:
                                partial = True
                                break
                            return {**err, "weighted_trade_url": link.get("url"), "applied_constraints": applied_constraints}
                        batch = got.get("result") if isinstance(got, dict) else None
                        listings.extend(x for x in (batch if isinstance(batch, list) else []) if isinstance(x, dict))
            finally:
                guard.save()
    except trade_price.LockBusy:
        return {
            "error": "busy",
            "weighted_trade_url": link.get("url"),
            "applied_constraints": applied_constraints,
            "message": "Another trade lookup is currently running. Try again in a few seconds.",
        }

    rates_fit = await _refresh_exchange_rates(listings, budget_currency, link["league"])
    evaluated: list[dict[str, Any]] = []
    engine_error = ""
    for entry in listings:
        item_text = listing_to_item_text(entry)
        cmp = await asyncio.to_thread(pob_engine.compare_item, build_xml, item_text)
        if not cmp:
            engine_error = str(getattr(pob_engine, "last_error", "") or "").strip()
            continue
        # Only the slot being upgraded: a ring's numbers in the other ring slot answer another question
        after_stats = next(
            (sl.get("stats") for sl in cmp.get("slots") or [] if sl.get("slot") == target["pob_slot"]), None
        )
        if not isinstance(after_stats, dict):
            continue
        before_stats = cmp.get("base") or base
        gain = score(before_stats, after_stats, dps_stat)
        price_amt, price_cur = _extract_price(entry)
        # Sellers price in whatever they like (exalted / chaos / divine). Normalize to the budget
        # currency via the cached poe.ninja rates so value ranking isn't limited to exact matches.
        price_in_budget = (
            _price_in_budget_currency(price_amt, price_cur, budget_currency)
            if rates_fit or price_cur == budget_currency
            else None
        )
        same_cur = price_in_budget is not None and price_in_budget > 0
        gain_per_unit = round(gain / price_in_budget, 2) if same_cur else None

        res_breaks = _extract_res_cap_breaks(before_stats, after_stats)
        spirit_breaks = _extract_spirit_breaks(before_stats, after_stats)
        attr_breaks = _extract_attr_breaks(before_stats, after_stats)
        has_break = bool(res_breaks or spirit_breaks or attr_breaks)

        dps_before = float(before_stats.get(dps_stat) or 0)
        dps_after = float(after_stats.get(dps_stat) or 0)
        ehp_before = float(before_stats.get("TotalEHP") or 0)
        ehp_after = float(after_stats.get("TotalEHP") or 0)
        dps_pct = round((dps_after / dps_before - 1) * 100, 1) if dps_before > 0 else 0.0
        ehp_pct = round((ehp_after / ehp_before - 1) * 100, 1) if ehp_before > 0 else 0.0

        sp_unres_b = before_stats.get("SpiritUnreserved")
        sp_unres_a = after_stats.get("SpiritUnreserved")
        helps_deficit = bool(
            isinstance(sp_unres_b, (int, float))
            and isinstance(sp_unres_a, (int, float))
            and sp_unres_b < 0
            and sp_unres_a > sp_unres_b
        )

        item_obj = entry.get("item") if isinstance(entry.get("item"), dict) else {}
        listing_obj = entry.get("listing") if isinstance(entry.get("listing"), dict) else {}
        # Flag tiny overpriced upgrades (<3% gain costing >50% of slot cap) rather than blindly hyping them.
        marginal_warning: str | None = None
        if (
            same_cur
            and price_in_budget is not None
            and per_slot_cap > 0
            and price_in_budget > per_slot_cap * 0.5
            and max(dps_pct, ehp_pct) < 3.0
        ):
            marginal_warning = (
                f"Marginal upgrade ({dps_pct:+.1f}% DPS / {ehp_pct:+.1f}% EHP) "
                f"for {price_amt:g} {price_cur} — likely overpriced for this slot."
            )
        elif 0 < gain < MIN_GAIN:
            marginal_warning = f"Small upgrade only ({dps_pct:+.1f}% DPS / {ehp_pct:+.1f}% EHP)."

        # Log LOCAL_VS_LIVE_MISMATCH when a unique's cached poe.ninja price diverges sharply from live trade2.
        if item_obj.get("rarity") == "Unique" or item_obj.get("frameType") == 3:
            try:
                from app.economy_cache import economy_cache, log_price_mismatch

                local_entry = economy_cache.lookup(
                    str(item_obj.get("name") or ""),
                    str(item_obj.get("typeLine") or ""),
                )
                live_div = economy_cache.to_divine(price_amt, price_cur) if (price_amt and price_cur) else None
                if local_entry and local_entry.div_value > 0 and live_div and live_div > 0:
                    log_price_mismatch(
                        item_name=str(item_obj.get("name") or item_obj.get("typeLine") or ""),
                        local_div=local_entry.div_value,
                        live_div=live_div,
                        context=f"find_best:{target['slot']}",
                    )
            except Exception:
                pass

        evaluated.append(
            {
                "name": " ".join(p for p in (item_obj.get("name"), item_obj.get("typeLine")) if p).strip(),
                "price_amount": price_amt,
                "price_currency": price_cur,
                "price_in_budget_currency": (
                    round(price_in_budget, 2)
                    if price_in_budget is not None and price_cur != budget_currency
                    else None
                ),
                "gain": round(gain, 1),
                "gain_per_unit": gain_per_unit,
                "dps_before": round(dps_before),
                "dps_after": round(dps_after),
                "dps_pct": dps_pct,
                "ehp_before": round(ehp_before),
                "ehp_after": round(ehp_after),
                "ehp_pct": ehp_pct,
                "spirit_before": round(float(before_stats.get("Spirit") or 0)),
                "spirit_after": round(float(after_stats.get("Spirit") or 0)),
                "spirit_unreserved_before": round(float(sp_unres_b)) if isinstance(sp_unres_b, (int, float)) else None,
                "spirit_unreserved_after": round(float(sp_unres_a)) if isinstance(sp_unres_a, (int, float)) else None,
                "res_cap_breaks": res_breaks,
                "spirit_breaks": spirit_breaks,
                "attr_breaks": attr_breaks,
                "has_break": has_break,
                "helps_spirit_deficit": helps_deficit,
                "marginal_warning": marginal_warning,
                "mods": _extract_listing_mods(entry),
                "direct_trade_url": _direct_item_url(link["league"], entry, category_opt, query_table=query_table),
                "seller": (listing_obj.get("account") or {}).get("name") or "",
                "whisper": str(listing_obj.get("whisper") or ""),
            }
        )

    if not evaluated:
        # Listings were found but none could be judged: that is a failure, not "nothing for sale"
        if listings:
            reason = engine_error or f"PoB2 has no {target['pob_slot']} slot for these items in this build"
            message = f"Found {len(listings)} listing(s), but PoB2 could not compare any of them: {reason}"
        else:
            message = "The matching listings were sold or removed before PoB2 could check them. Try again."
        return {
            "error": "comparison_failed" if listings else "listings_gone",
            "slot": target["slot"],
            "weighted_trade_url": link.get("url"),
            "live_search_url": live_search_url,
            "applied_constraints": applied_constraints,
            "message": message,
        }

    winner, runner_ups = _rank_listings(evaluated)
    empty_message = None
    if not winner and runner_ups:
        empty_message = (
            f"Checked {len(evaluated)} listing(s): every upgrade among them breaks a resistance cap, Spirit or an "
            "attribute requirement, so there is no winner. The runner-ups say what each one breaks."
        )
    elif not winner:
        empty_message = (
            f"Checked {len(evaluated)} listing(s), but none were a net PoB2 upgrade over your current item."
        )
    return {
        "slot": target["slot"],
        "current": target["current"],
        "query_source": query_source,
        "min_weight": min_weight,
        "weight_relax_factor": weight_relax_factor,
        "instant_buyout_only": instant_buyout_only,
        "applied_constraints": applied_constraints,
        "partial": partial,
        "budget_plan": {
            "total_budget": total_budget,
            "per_slot_cap": per_slot_cap,
            "currency": budget_currency,
            "note": (
                f"Capped at {per_slot_cap:g} {budget_currency} per slot (your max per item)."
                if custom_cap
                else (
                    f"Capped at {per_slot_cap:g} {budget_currency} per slot "
                    f"(~{int(DEFAULT_PER_SLOT_SHARE * 100)}% of {total_budget:g} {budget_currency}) "
                    "so you can upgrade 2-3 slots instead of spending everything on one item."
                )
            ),
        },
        "weighted_trade_url": link.get("url"),
        "live_search_url": live_search_url,
        "sort_hint": _SORT_HINT,
        "paste_tip": _PASTE_TIP,
        "guide_slot": guide_slot,
        "evaluated_count": len(evaluated),
        "dps_stat": dps_stat,
        "winner": winner,
        "runner_ups": runner_ups,
        "message": empty_message,
        "disclosure": trade_price.DISCLOSURE,
    }
