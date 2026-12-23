"""PoB2's own weighted trade search for one slot, with what the replacement must keep.

``pob_engine.trade_weights`` runs PoB2's ``TradeQueryGenerator`` like "Find best" in the desktop Trader.
On top of it come floors for what the build would lose with the item it wears now (Spirit, skill
levels, resistances, attributes), so the search does not fill up with items the character cannot use.
"""

from __future__ import annotations

import asyncio
import copy
import math
import re
from typing import Any

from app.build_limits import ATTRIBUTES
from app.item_compare import POB_TO_PAPERDOLL_ALL_SETS
from app.item_upgrades import ELEMENTAL_RESISTANCES, RESIST_CAP, res_ignored
from app.pob_engine import pob_engine
from app.tools.trade import encode_pob_trade_url, load_trade_data, pick_default_league, resolve_stat
from app.weighted_trade import _REASONS as REASONS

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

NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_STAT_PREFIX_RE = re.compile(r"^(pseudo|explicit|implicit|fractured|crafted|enchant|rune|augment|desecrated|sanctum|skill):(.+)$", re.I)
_SKILL_LEVEL_RE = re.compile(r"^\+(\d+) to Level of all .*Skills$", re.I)

# A repeated search may lower PoB2's minimum weight, but not below this share of it
MIN_WEIGHT_RELAX = 0.75
# The trade site only runs a weighted sum for a logged-in player; a shorter link still opens faster
_MAX_LINK_FILTERS = 16
_MIN_WEIGHT_FILTERS = 8

SORT_HINT = (
    "Log in on the trade site first: it refuses Weighted Sum searches without a login. "
    "On the trade page, click 'Sum' at the bottom to sort by highest Weighted Sum."
)
PASTE_TIP = (
    "PoE's Copy Item text doesn't include price — add the price (e.g. '4 div') next to each pasted item "
    "so I can compare value per divine."
)


def resolve_pob_slot(slot: str | None) -> str:
    """PoB2's name of a slot given in any common form ("ring1", "leftRing", "Off Hand"); weapon 1 when none is given."""
    raw = (slot or "").strip()
    if not raw:
        return "Weapon 1"
    key = raw.lower()
    return _SLOT_ALIASES.get(key) or _PAPERDOLL_TO_POB.get(key) or raw


def slot_in_active_set(audit: dict[str, Any] | None, pob_slot: str) -> str:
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


def _weight_entry(stat: Any, multiplier: Any) -> dict[str, Any] | None:
    """One PoB2 stat weight; None for one that is switched off (zero), negative or not a number.

    These weigh PoB2's output stats, so a negative weight would turn the ranking around.
    """
    try:
        value = 1.0 if multiplier in (None, "") else float(multiplier)
    except (TypeError, ValueError):
        value = 1.0
    if not (math.isfinite(value) and value > 0):
        return None
    name = str(stat).strip()
    return {"stat": _STAT_WEIGHT_ALIASES.get(name.lower().replace(" ", ""), name), "weightMult": value}


def parse_stat_weights(raw: str | list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Parse ``"TotalDPS:1.0,TotalEHP:0.4"`` into PoB2 ``TradeQueryGenerator`` ``statWeights``."""
    if isinstance(raw, list):
        pairs = [(entry.get("stat"), entry.get("weightMult")) for entry in raw if isinstance(entry, dict)]
    else:
        parts = [part.partition(":") for part in str(raw or "").split(",")]
        pairs = [(name.strip(), value.strip()) for name, _, value in parts]
    weights = [entry for stat, value in pairs if stat and (entry := _weight_entry(stat, value))]
    return weights or [{"stat": "TotalDPS", "weightMult": 1.0}]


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
        return NUMBER_RE.sub("#", str(line)).strip().lower()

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


def _floor(text: str, minimum: int, reason: str, stat_type: str | None = None) -> dict[str, Any]:
    return {"text": text, "stat_type": stat_type, "min": minimum, "reason": reason}


def _spirit_floor(base: dict[str, Any], without: dict[str, Any]) -> list[dict[str, Any]]:
    """The item's Spirit, when the build has none to spare."""
    lost = round(float(base.get("Spirit") or 0) - float(without.get("Spirit") or 0))
    free_now, free_then = base.get("SpiritUnreserved"), without.get("SpiritUnreserved")
    none_free = isinstance(free_now, (int, float)) and free_now <= 0
    runs_short = isinstance(free_then, (int, float)) and free_then < 0
    if lost < 10 or not (none_free or runs_short):
        return []
    return [_floor(f"+{lost} to Spirit", lost, f"Keep current Spirit (+{lost})")]


def _skill_level_floors(lines: list[str], idle: set[str]) -> list[dict[str, Any]]:
    """"+N to Level of all ... Skills" carries most of a skill build's damage.

    An item without it, or with fewer levels, can still reach the weighted sum on paper through many small mods.
    """
    floors = []
    for line in lines:
        text = str(line).strip()
        levels = _SKILL_LEVEL_RE.match(text)
        if levels and line not in idle:
            floors.append(_floor(text, int(levels[1]), f"Keep {text}"))
    return floors


def _resistance_floors(base: dict[str, Any], without: dict[str, Any]) -> list[dict[str, Any]]:
    floors = []
    for key, label in ELEMENTAL_RESISTANCES:
        left = float(without.get(key) or 0)
        if float(base.get(key) or 0) >= RESIST_CAP > left and not res_ignored(without, key):
            need = math.ceil(RESIST_CAP - left)
            reason = f"Keep {label} Res capped (drops to {round(left)}% without slot)"
            floors.append(_floor(f"+{need}% to {label} Resistance", need, reason, "pseudo"))
    return floors


def _attribute_floors(base: dict[str, Any], without: dict[str, Any]) -> list[dict[str, Any]]:
    """Without these the few listings that get checked are mostly items the character could not wear."""
    floors = []
    for key, label in ATTRIBUTES:
        required = float(without.get(f"Req{key}") or 0)
        need = math.ceil(required - float(without.get(key) or 0))
        if need > 0 and float(base.get(key) or 0) >= float(base.get(f"Req{key}") or 0):
            reason = f"Keep {label} for your gear and gems (+{need} of {round(required)} required)"
            floors.append(_floor(f"+{need} total to {label}", need, reason, "pseudo"))
    return floors


def compute_slot_constraints(
    audit: dict[str, Any] | None, pob_slot: str, *, idle_levels: set[str] | None = None
) -> list[dict[str, Any]]:
    """What a replacement for ``pob_slot`` must have so that the build loses no Spirit, skill level, cap or requirement.

    ``idle_levels``: skill level lines that do nothing for this build (see ``_idle_skill_levels``).
    """
    audit = audit or {}
    base = audit.get("base") or {}
    entry = next((s for s in audit.get("slots") or [] if s.get("slot") == pob_slot), None) or {}
    without = entry.get("without")
    if not isinstance(without, dict):
        return []
    dps_stat = str(audit.get("dps_stat") or "CombinedDPS")
    gives_damage = float(without.get(dps_stat) or 0) < float(base.get(dps_stat) or 0)
    return [
        *_spirit_floor(base, without),
        *(_skill_level_floors(entry.get("skill_levels") or [], idle_levels or set()) if gives_damage else []),
        *_resistance_floors(base, without),
        *_attribute_floors(base, without),
    ]


def _required_stat(item: dict[str, Any] | str) -> tuple[str, str | None, float | int, str]:
    """(mod text, stat type, minimum, label) of a floor above or of the player's own text ("pseudo:+30% to ...")."""
    given = item if isinstance(item, dict) else {"text": item}
    label = str(given.get("text") or "").strip()
    text, stat_type, minimum = label, given.get("stat_type"), given.get("min")
    prefix = _STAT_PREFIX_RE.match(text)
    if prefix and not stat_type:
        stat_type, text = prefix[1].lower(), prefix[2].strip()
    if minimum is None:
        number = NUMBER_RE.search(text)
        minimum = float(number[0]) if number else 1
        minimum = int(minimum) if float(minimum).is_integer() else minimum
    return text, stat_type, minimum, str(given.get("reason") or label).strip()


def _resolve_required_stats(
    required: list[dict[str, Any] | str], stats_data: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """(mods with one trade id, groups for mods with several, labels of what was applied).

    A mod the site lists under several ids (PoE 2's ``# to Spirit`` has two) needs an "at least 1 of"
    group: asking for all of its ids at once matches nothing.
    """
    mods: list[dict[str, Any]] = []
    groups: list[dict[str, Any]] = []
    applied: list[str] = []
    seen: set[tuple[str, ...]] = set()
    for item in required:
        text, stat_type, minimum, label = _required_stat(item)
        if not text:
            continue
        hit = resolve_stat(text, stats_data, stat_type=stat_type)
        if "error" in hit and stat_type == "pseudo":
            hit = resolve_stat(text, stats_data, stat_type=None)
        ids = tuple(dict.fromkeys(hit.get("ids") or filter(None, [hit.get("id")])))
        if "error" in hit or not ids or ids in seen:
            continue
        seen.add(ids)
        if len(ids) == 1:
            mods.append({"tradeId": ids[0], "value": minimum})
        else:
            filters = [{"id": sid, "value": {"min": minimum}} for sid in ids]
            groups.append({"type": "count", "value": {"min": 1}, "filters": filters})
        applied.append(label)
    return mods, groups, applied


def _trim_query_complexity(query: dict[str, Any], *, max_total_filters: int = _MAX_LINK_FILTERS) -> dict[str, Any]:
    """A copy of a weighted query without empty groups and without its lowest weights; required mods all stay."""
    trimmed = copy.deepcopy(query)
    groups = [g for g in trimmed.get("stats") or [] if isinstance(g, dict)]
    groups = [g for g in groups if g.get("filters") or g.get("type") not in ("and", "not")]
    required = sum(len(g.get("filters") or []) for g in groups if g.get("type") != "weight")
    room = max(_MIN_WEIGHT_FILTERS, max_total_filters - required)
    for group in groups:
        if group.get("type") == "weight" and len(group.get("filters") or []) > room:
            group["filters"].sort(key=lambda f: -abs(float((f.get("value") or {}).get("weight") or 0)))
            del group["filters"][room:]
    trimmed["stats"] = groups
    return trimmed


def _site_query(query: dict[str, Any], count_groups: list[dict[str, Any]]) -> dict[str, Any]:
    """PoB2's query in the form the trade site takes, with the extra required groups."""
    query = {**query, "stats": [*(query.get("stats") or []), *count_groups]}
    # PoB2 writes "mirrored": false, the site expects {"option": "false"}
    misc = ((query.get("filters") or {}).get("misc_filters") or {}).get("filters")
    for key in ("mirrored", "corrupted"):
        if isinstance(misc, dict) and isinstance(misc.get(key), bool):
            misc[key] = {"option": str(misc[key]).lower()}
    return _trim_query_complexity(query)


def _relax_min_weight(query: dict[str, Any], relax: float) -> float | None:
    """Lower the query's minimum weight to ``relax`` of it. Returns the new minimum, None when nothing changed."""
    weighted = next((g for g in query["stats"] if g.get("type") == "weight"), {})
    limits = weighted.get("value")
    if relax >= 1.0 or not isinstance(limits, dict) or not isinstance(limits.get("min"), (int, float)):
        return None
    limits["min"] = round(float(limits["min"]) * relax, 4)
    return limits["min"]


async def generate_pob_trade_link(
    build_xml: str,
    slot: str,
    *,
    weights: str | list[dict[str, Any]] | None = None,
    max_price: float | None = None,
    currency: str = "divine",
    max_level: int | None = None,
    league: str | None = None,
    instant_buyout_only: bool = True,
    required_stats: list[str] | None = None,
    auto_constraints: bool = True,
    audit: dict[str, Any] | None = None,
    weight_relax_factor: float = 1.0,
) -> dict[str, Any]:
    """Generate the EXACT PoB2 ``TradeQueryGenerator`` query + compact gzipped trade2 URL."""
    pob_slot = resolve_pob_slot(slot)
    stat_weights = parse_stat_weights(weights)
    try:
        data = await load_trade_data()
    except Exception as exc:  # network / Cloudflare problems
        message = f"Could not load official trade data from pathofexile.com: {exc}"
        return {"ok": False, "error": "trade_data_unavailable", "message": message, "slot": pob_slot}
    stats_data = data.get("stats") or []

    if audit is None and (auto_constraints or pob_slot.startswith("Weapon")):
        audit = await asyncio.to_thread(pob_engine.audit_items, build_xml)
    pob_slot = slot_in_active_set(audit, pob_slot)

    req_specs: list[dict[str, Any] | str] = []
    if auto_constraints:
        idle_levels = await asyncio.to_thread(_idle_skill_levels, build_xml, audit, pob_slot)
        req_specs.extend(compute_slot_constraints(audit, pob_slot, idle_levels=idle_levels))
    if required_stats:
        req_specs.extend(required_stats)

    required_mods, count_groups, applied_constraints = _resolve_required_stats(req_specs, stats_data)

    answer = await asyncio.to_thread(
        pob_engine.trade_weights,
        build_xml,
        pob_slot,
        stat_weights,
        max_level,
        max_price=max_price,
        currency=currency or "divine",
        required_mods=required_mods,
        trade_type=1 if instant_buyout_only else 2,
        # The search is for whole items as they are sold, and also for a slot that is still empty
        as_listed=True,
        allow_empty=True,
    )
    if not answer or not isinstance(answer.get("query"), dict):
        code = (answer or {}).get("unavailable") or ("engine_error" if pob_engine.available() else "engine_unavailable")
        return {"ok": False, "error": code, "message": REASONS.get(code, REASONS["engine_error"]), "slot": pob_slot}
    weighted = answer["query"]["stats"][0]
    base_min_weight, stat_count = weighted["value"]["min"], len(weighted["filters"])
    query_table = _site_query(answer["query"], count_groups)
    relax = max(MIN_WEIGHT_RELAX, min(1.0, float(weight_relax_factor or 1.0)))
    min_weight = _relax_min_weight(query_table, relax)
    resolved_league = (league or "").strip() or pick_default_league(data.get("leagues") or [])
    url = encode_pob_trade_url(resolved_league, query_table)
    return {
        "ok": True,
        "source": "pob2_trade_query_generator",
        "slot": pob_slot,
        "league": resolved_league,
        "stat_weights": stat_weights,
        "stat_count": stat_count,
        "min_weight": base_min_weight if min_weight is None else min_weight,
        "base_min_weight": base_min_weight,
        "weight_relax_factor": relax,
        "max_price": max_price,
        "currency": currency if max_price else None,
        "status": (query_table.get("status") or {}).get("option"),
        "applied_constraints": applied_constraints,
        "sort_hint": SORT_HINT,
        "paste_tip": PASTE_TIP,
        "url": url,
        "query": {"query": query_table, "sort": {"statgroup.0": "desc"}},
    }
