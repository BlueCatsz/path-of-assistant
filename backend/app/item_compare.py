from __future__ import annotations

import re
from typing import Any

from app.item_parser import (
    HIGHLIGHT_PATTERNS,
    RES_PATTERNS,
    parse_poe2_items,
    parse_single_item,
)
from app.weapon_dps import weapon_dps_from_base

# Maps PoE 2 Item Class strings (case-insensitive, English + Turkish) to PoB2 / Mobalytics paperdoll slot keys.
WEAPON_CLASSES = {
    # English
    "bows",
    "crossbows",
    "quarterstaves",
    "staves",
    "two hand swords",
    "two hand axes",
    "two hand maces",
    "one hand swords",
    "one hand axes",
    "one hand maces",
    "wands",
    "sceptres",
    "spears",
    "daggers",
    "claws",
    "flails",
    "traps",
    # Turkish
    "yay",
    "yaylar",
    "arbalet",
    "arbaletler",
    "tatar yayı",
    "çeyrek asa",
    "çeyrek asalar",
    "asa",
    "asalar",
    "değnek",
    "değnekler",
    "asa-değnek",
    "tek elli kılıç",
    "tek elli kılıçlar",
    "iki elli kılıç",
    "iki elli kılıçlar",
    "tek elli balta",
    "tek elli baltalar",
    "iki elli balta",
    "iki elli baltalar",
    "tek elli gürz",
    "tek elli gürzler",
    "iki elli gürz",
    "iki elli gürzler",
    "mızrak",
    "mızraklar",
    "hançer",
    "hançerler",
    "pençe",
    "pençeler",
    "topuz",
    "gürz",
    "kılıç",
    "balta",
}

OFFHAND_CLASSES = {
    # English
    "quivers",
    "shields",
    "foci",
    "bucklers",
    # Turkish
    "okluk",
    "okluklar",
    "kalkan",
    "kalkanlar",
    "odak",
    "odaklar",
    "küçük kalkan",
}

SLOT_CLASS_MAP: dict[str, list[str]] = {
    # English
    "helmets": ["helmet"],
    "body armours": ["body"],
    "gloves": ["gloves"],
    "boots": ["boots"],
    "amulets": ["amulet"],
    "belts": ["belt"],
    "rings": ["leftRing", "rightRing"],
    "life flasks": ["flask1", "flask2"],
    "mana flasks": ["flask2", "flask1"],
    "charms": ["charm1", "charm2", "charm3"],
    # Turkish
    "miğfer": ["helmet"],
    "miğferler": ["helmet"],
    "kask": ["helmet"],
    "kasklar": ["helmet"],
    "başlık": ["helmet"],
    "gövde zırhı": ["body"],
    "gövde zırhları": ["body"],
    "zırh": ["body"],
    "eldiven": ["gloves"],
    "eldivenler": ["gloves"],
    "çizme": ["boots"],
    "çizmeler": ["boots"],
    "bot": ["boots"],
    "botlar": ["boots"],
    "muska": ["amulet"],
    "muskalar": ["amulet"],
    "kolye": ["amulet"],
    "kolyeler": ["amulet"],
    "kemer": ["belt"],
    "kemerler": ["belt"],
    "yüzük": ["leftRing", "rightRing"],
    "yüzükler": ["leftRing", "rightRing"],
    "can şişesi": ["flask1", "flask2"],
    "can şişeleri": ["flask1", "flask2"],
    "mana şişesi": ["flask2", "flask1"],
    "mana şişeleri": ["flask2", "flask1"],
    "tılsım": ["charm1", "charm2", "charm3"],
    "tılsımlar": ["charm1", "charm2", "charm3"],
}

SLOT_LABELS: dict[str, str] = {
    "mainHand": "Main Hand",
    "offHand": "Off Hand",
    "helmet": "Helmet",
    "body": "Body Armour",
    "gloves": "Gloves",
    "boots": "Boots",
    "amulet": "Amulet",
    "belt": "Belt",
    "leftRing": "Left Ring",
    "rightRing": "Right Ring",
    "extraRing": "Ring 3",
    "flask1": "Flask 1",
    "flask2": "Flask 2",
    "charm1": "Charm 1",
    "charm2": "Charm 2",
    "charm3": "Charm 3",
}

_POB_STAT_DPS_RE = re.compile(
    r"Total DPS:\s*([\d.]+)\s*\(pDPS\s*([\d.]+)\s*/\s*eDPS\s*([\d.]+)\)",
    re.IGNORECASE,
)
_POB_STAT_NUM_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)")
_RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)")


def infer_candidate_slots(item: dict[str, Any]) -> list[str]:
    """Determine which equipped PoB2 slot(s) a parsed Ctrl+C item corresponds to."""
    raw_class = (item.get("item_class") or "").strip().lower()
    if raw_class in WEAPON_CLASSES:
        return ["mainHand"]
    if raw_class in OFFHAND_CLASSES:
        return ["offHand"]
    if raw_class in SLOT_CLASS_MAP:
        return list(SLOT_CLASS_MAP[raw_class])

    # Fallback: infer from base_type when Item Class header was omitted or unknown locale
    base = (item.get("base_type") or item.get("name") or "").lower()
    if any(k in base for k in ("bow", "crossbow", "quarterstaff", "staff", "wand", "sceptre", "mace", "sword", "axe", "spear", "flail", "yay", "arbalet", "asa", "değnek", "kılıç", "balta", "gürz", "mızrak")):
        return ["mainHand"]
    if any(k in base for k in ("quiver", "shield", "focus", "buckler", "okluk", "kalkan", "odak")):
        return ["offHand"]
    if any(k in base for k in ("helm", "hood", "circlet", "mask", "crown", "cap", "tiara", "miğfer", "kask", "başlık")):
        return ["helmet"]
    if any(k in base for k in ("armour", "robe", "vest", "plate", "coat", "brigandine", "tunic", "jacket", "raiment", "garb", "zırh", "cübbe")):
        return ["body"]
    if any(k in base for k in ("gloves", "gauntlets", "mitts", "wraps", "bracers", "eldiven", "kolluk")):
        return ["gloves"]
    if any(k in base for k in ("boots", "greaves", "slippers", "shoes", "sandals", "çizme", "bot")):
        return ["boots"]
    if any(k in base for k in ("amulet", "muska", "kolye")):
        return ["amulet"]
    if any(k in base for k in ("belt", "sash", "kemer", "kuşak")):
        return ["belt"]
    if any(k in base for k in ("ring", "yüzük")):
        return ["leftRing", "rightRing"]
    if any(k in base for k in ("charm", "tılsım")):
        return ["charm1", "charm2", "charm3"]
    if any(k in base for k in ("flask", "şişe")):
        return ["flask1", "flask2"]
    return []


def _extract_metrics_from_equipped(equipped: dict[str, Any]) -> dict[str, Any]:
    """Normalize an equipped PoB2 / Mobalytics item into comparable dps/defences/resistances/highlights."""
    if isinstance(equipped.get("parsed_full"), dict) and "error" not in equipped["parsed_full"]:
        pf = equipped["parsed_full"]
        return {
            "dps": dict(pf.get("dps") or {}),
            "defences": dict(pf.get("defences") or {}),
            "resistances": dict(pf.get("resistances") or {}),
            "highlights": dict(pf.get("highlights") or {}),
        }

    # Reconstruct metrics from PoB XML item's stats + modifiers arrays
    stats_lines = [str(s) for s in (equipped.get("stats") or [])]
    mods = [str(m) for m in (equipped.get("modifiers") or [])]

    dps: dict[str, float] = {}
    defences: dict[str, float] = {}

    phys_avg = 0.0
    ele_avg = 0.0
    chaos_avg = 0.0
    aps: float | None = None
    crit: float | None = None

    for line in stats_lines:
        m_pre = _POB_STAT_DPS_RE.search(line)
        if m_pre:
            dps["total_dps"] = round(float(m_pre.group(1)), 2)
            dps["physical_dps"] = round(float(m_pre.group(2)), 2)
            dps["elemental_dps"] = round(float(m_pre.group(3)), 2)
            continue

        low = line.lower()
        if low.startswith("physical damage:"):
            phys_avg += sum((float(a) + float(b)) / 2.0 for a, b in _RANGE_RE.findall(line))
        elif low.startswith(("elemental damage:", "fire damage:", "cold damage:", "lightning damage:")):
            ele_avg += sum((float(a) + float(b)) / 2.0 for a, b in _RANGE_RE.findall(line))
        elif low.startswith("chaos damage:"):
            chaos_avg += sum((float(a) + float(b)) / 2.0 for a, b in _RANGE_RE.findall(line))
        elif low.startswith("attacks per second:"):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                aps = float(m.group(1))
        elif low.startswith(("critical hit chance:", "critical strike chance:")):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                crit = float(m.group(1))
        elif low.startswith("armour:"):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                defences["armour"] = float(m.group(1))
        elif low.startswith(("evasion:", "evasion rating:")):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                defences["evasion_rating"] = float(m.group(1))
        elif low.startswith("energy shield:"):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                defences["energy_shield"] = float(m.group(1))
        elif low.startswith("block chance:"):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                defences["block_chance"] = float(m.group(1))
        elif low.startswith("spirit:"):
            m = _POB_STAT_NUM_RE.search(line.split(":", 1)[1])
            if m:
                defences["spirit"] = float(m.group(1))

    if not dps and aps and (phys_avg > 0 or ele_avg > 0 or chaos_avg > 0):
        pdps = round(phys_avg * aps, 2)
        edps = round(ele_avg * aps, 2)
        cdps = round(chaos_avg * aps, 2)
        dps = {
            "physical_dps": pdps,
            "elemental_dps": edps,
            "chaos_dps": cdps,
            "total_dps": round(pdps + edps + cdps, 2),
            "attacks_per_second": aps,
        }
        if crit is not None:
            dps["critical_hit_chance_pct"] = crit

    if not dps:
        # PoB2 imports carry no damage lines: work the weapon DPS out from its base type and mods
        for base_name in (equipped.get("base_type"), equipped.get("item_class")):
            computed = weapon_dps_from_base(base_name, mods, equipped.get("quality"))
            if computed:
                dps = computed
                break

    res_totals = {"fire": 0, "cold": 0, "lightning": 0, "chaos": 0}
    highlights: dict[str, int] = {}

    for mod in mods:
        all_ele = RES_PATTERNS["all_elemental"].search(mod)
        if all_ele:
            val = int(all_ele.group(1) or all_ele.group(2))
            res_totals["fire"] += val
            res_totals["cold"] += val
            res_totals["lightning"] += val

        for elem in ("fire", "cold", "lightning", "chaos"):
            m = RES_PATTERNS[elem].search(mod)
            if m:
                res_totals[elem] += int(m.group(1) or m.group(2))

        for stat_key, pat in HIGHLIGHT_PATTERNS.items():
            m = pat.search(mod)
            if m:
                highlights[stat_key] = highlights.get(stat_key, 0) + int(m.group(1))

    non_zero_res = {k: v for k, v in res_totals.items() if v > 0}
    if non_zero_res:
        non_zero_res["total_elemental_res"] = (
            res_totals["fire"] + res_totals["cold"] + res_totals["lightning"]
        )

    return {
        "dps": dps,
        "defences": defences,
        "resistances": non_zero_res,
        "highlights": highlights,
    }


def _compute_resistance_impact(
    res_deltas: dict[str, int],
    pob_resistances: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Project live PoB2 resistance caps after swapping the candidate item."""
    if not pob_resistances:
        return [], []

    impacts: list[dict[str, Any]] = []
    warnings: list[str] = []

    for elem, label in (
        ("fire", "Fire"),
        ("cold", "Cold"),
        ("lightning", "Lightning"),
        ("chaos", "Chaos"),
    ):
        delta = res_deltas.get(elem, 0)
        if delta == 0:
            continue
        current = pob_resistances.get(elem)
        overcap = pob_resistances.get(f"{elem}_overcap")
        if current is None:
            continue
        cap = 75
        uncapped = int(current) + int(overcap or 0)
        projected_uncapped = uncapped + delta
        projected_effective = min(cap, projected_uncapped)
        status = "neutral"

        if elem != "chaos":
            if int(current) >= cap and projected_effective < cap:
                status = "drops_below_cap"
                warnings.append(
                    f"{label} Res drops below cap ({int(current)}% -> {projected_effective}%)"
                )
            elif int(current) < cap and projected_effective >= cap:
                status = "reaches_cap"
            elif delta > 0:
                status = "gain"
            elif delta < 0:
                status = "loss"
        else:
            status = "gain" if delta > 0 else "loss"

        impacts.append(
            {
                "element": elem,
                "label": label,
                "current": int(current),
                "overcap": int(overcap or 0),
                "delta": delta,
                "projected": projected_effective,
                "projected_uncapped": projected_uncapped,
                "status": status,
            }
        )

    return impacts, warnings


_POB_TO_PAPERDOLL = {
    "Weapon 1": "mainHand",
    "Weapon 2": "offHand",
    "Helmet": "helmet",
    "Body Armour": "body",
    "Gloves": "gloves",
    "Boots": "boots",
    "Amulet": "amulet",
    "Belt": "belt",
    "Ring 1": "leftRing",
    "Ring 2": "rightRing",
    "Ring 3": "extraRing",
    "Flask 1": "flask1",
    "Flask 2": "flask2",
    "Charm 1": "charm1",
    "Charm 2": "charm2",
    "Charm 3": "charm3",
}
_CHARACTER_DPS_THRESHOLD_PCT = 2.0


def character_impact_from_pob(
    pob_calc: dict[str, Any] | None, matched_slot: str | None
) -> dict[str, Any] | None:
    """Turn a PoB2 engine result into before/after character stats for the matched paperdoll slot."""
    if not pob_calc or not pob_calc.get("ok"):
        return None
    slots = pob_calc.get("slots") or []
    if not slots:
        return None
    chosen = next(
        (s for s in slots if _POB_TO_PAPERDOLL.get(str(s.get("slot"))) == matched_slot),
        slots[0],
    )
    base = pob_calc.get("base") or {}
    after = chosen.get("stats") or {}
    dps_stat = str(pob_calc.get("dps_stat") or "CombinedDPS")

    def _num(stats: dict[str, Any], key: str) -> float | None:
        v = stats.get(key)
        return float(v) if isinstance(v, (int, float)) else None

    dps_before = _num(base, dps_stat)
    dps_after = _num(after, dps_stat)
    if dps_before is None or dps_after is None:
        dps_before, dps_after = _num(base, "TotalDPS"), _num(after, "TotalDPS")
    impact: dict[str, Any] = {
        "source": "PoB2",
        "pob_slot": chosen.get("slot"),
        "slot": _POB_TO_PAPERDOLL.get(str(chosen.get("slot"))),
        "dps_stat": dps_stat,
        "dps_label": "Full DPS" if dps_stat == "FullDPS" else "Combined DPS",
        "dps_before": round(dps_before, 1) if dps_before is not None else None,
        "dps_after": round(dps_after, 1) if dps_after is not None else None,
        "dps_pct": None,
        # Mod lines PoB2 could not read: they are left out of the numbers above
        "unsupported": [str(x) for x in (pob_calc.get("unsupported") or []) if x],
    }
    if dps_before and dps_after is not None and dps_before > 0:
        impact["dps_pct"] = round((dps_after - dps_before) / dps_before * 100.0, 1)

    for key, label in (("Life", "life"), ("EnergyShield", "energy_shield"), ("TotalEHP", "ehp")):
        b, a = _num(base, key), _num(after, key)
        if b is not None and a is not None:
            impact[f"{label}_before"] = round(b, 1)
            impact[f"{label}_after"] = round(a, 1)
    res: dict[str, dict[str, float]] = {}
    for key, label in (("FireResist", "fire"), ("ColdResist", "cold"), ("LightningResist", "lightning"), ("ChaosResist", "chaos")):
        b, a = _num(base, key), _num(after, key)
        if b is not None and a is not None and b != a:
            res[label] = {"before": b, "after": a}
    impact["resistances"] = res
    return impact


def compare_item_against_build(
    raw_text: str,
    loaded_build: dict[str, Any] | None = None,
    slot_override: str | None = None,
    pob_calc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse a PoE 2 Ctrl+C item and compare it deterministically against the equipped slot in loaded_build.

    ``pob_calc`` is the optional result of equipping the item in the user's own PoB2
    (see ``app.pob_engine``); when present the verdict follows PoB2's character DPS.
    """
    parsed_list = parse_poe2_items(raw_text)
    if not parsed_list:
        single = parse_single_item(raw_text)
        if "error" in single:
            raise ValueError("Clipboard text is not a valid Path of Exile 2 Ctrl+C item.")
        candidate = single
    else:
        candidate = parsed_list[0]

    candidate_slots = infer_candidate_slots(candidate)
    build_items: list[dict[str, Any]] = []
    if loaded_build and loaded_build.get("variants"):
        build_items = list((loaded_build["variants"][0] or {}).get("items") or [])

    items_by_slot = {
        str(it.get("slot")): it for it in build_items if it.get("slot")
    }

    # Allow user to toggle between matching slots (e.g., Left Ring vs Right Ring)
    available_slots = [s for s in candidate_slots if s in items_by_slot]
    matched_slot: str | None = None
    if slot_override and slot_override in items_by_slot:
        matched_slot = slot_override
    elif available_slots:
        matched_slot = available_slots[0]
    elif candidate_slots:
        matched_slot = candidate_slots[0]

    equipped = items_by_slot.get(matched_slot) if matched_slot else None
    if not equipped:
        return {
            "verdict": "inspect",
            "matched_slot": matched_slot,
            "matched_slot_label": SLOT_LABELS.get(matched_slot or "", matched_slot or "Unmatched"),
            "available_slots": [
                {"slot": s, "label": SLOT_LABELS.get(s, s)} for s in available_slots
            ],
            "candidate": candidate,
            "equipped": None,
            "deltas": {},
            "resistance_impact": [],
            "warnings": [],
            "summary": (
                f"Parsed {candidate.get('name') or candidate.get('base_type') or 'Item'} "
                "(no equipped item in this slot to compare)."
            ),
        }

    eq_metrics = _extract_metrics_from_equipped(equipped)
    cand_dps = candidate.get("dps") or {}
    eq_dps = eq_metrics.get("dps") or {}

    deltas: dict[str, Any] = {}

    # 1. Weapon DPS delta
    cand_total = cand_dps.get("total_dps")
    eq_total = eq_dps.get("total_dps")
    if cand_total is not None and eq_total is not None and eq_total > 0:
        diff = round(cand_total - eq_total, 2)
        pct = round(((cand_total - eq_total) / eq_total) * 100.0, 1)
        deltas["dps"] = {
            "candidate_total": cand_total,
            "equipped_total": eq_total,
            "diff": diff,
            "pct": pct,
            "pdps_diff": round(
                (cand_dps.get("physical_dps") or 0.0) - (eq_dps.get("physical_dps") or 0.0),
                2,
            ),
            "edps_diff": round(
                (cand_dps.get("elemental_dps") or 0.0) - (eq_dps.get("elemental_dps") or 0.0),
                2,
            ),
            "cdps_diff": round(
                (cand_dps.get("chaos_dps") or 0.0) - (eq_dps.get("chaos_dps") or 0.0),
                2,
            ),
        }

    # 2. Defences delta
    cand_def = candidate.get("defences") or {}
    eq_def = eq_metrics.get("defences") or {}
    def_deltas: dict[str, float] = {}
    for key in ("armour", "evasion_rating", "energy_shield", "block_chance", "spirit"):
        c_val = cand_def.get(key)
        e_val = eq_def.get(key)
        if c_val is not None or e_val is not None:
            diff = round(float(c_val or 0.0) - float(e_val or 0.0), 1)
            if diff != 0:
                def_deltas[key] = diff
    if def_deltas:
        deltas["defences"] = def_deltas

    # 3. Resistance deltas
    cand_res = candidate.get("resistances") or {}
    eq_res = eq_metrics.get("resistances") or {}
    res_deltas: dict[str, int] = {}
    for elem in ("fire", "cold", "lightning", "chaos", "total_elemental_res"):
        diff = int(cand_res.get(elem, 0)) - int(eq_res.get(elem, 0))
        if diff != 0:
            res_deltas[elem] = diff
    if res_deltas:
        deltas["resistances"] = res_deltas

    # 4. Highlights deltas (Life, ES, Mana, Spirit, Movement Speed)
    cand_hi = candidate.get("highlights") or {}
    eq_hi = eq_metrics.get("highlights") or {}
    hi_deltas: dict[str, int] = {}
    for key in ("max_life", "max_es", "max_mana", "spirit", "movement_speed"):
        diff = int(cand_hi.get(key, 0)) - int(eq_hi.get(key, 0))
        if diff != 0:
            hi_deltas[key] = diff
    if hi_deltas:
        deltas["highlights"] = hi_deltas

    # 5. Live PoB2 resistance cap impact
    pob_res = ((loaded_build or {}).get("pob_stats") or {}).get("resistances")
    res_impact, warnings = _compute_resistance_impact(res_deltas, pob_res)

    # 6. Character impact from the user's own PoB2 (exact, when available)
    character = character_impact_from_pob(pob_calc, matched_slot)
    if character:
        deltas["character"] = character

    # 7. Verdict heuristic (transparent, deterministic)
    verdict = "sidegrade"
    summary_parts: list[str] = []

    char_pct = character.get("dps_pct") if character else None
    if char_pct is not None:
        sign = "+" if char_pct > 0 else ""
        summary_parts.append(f"{sign}{char_pct}% Character DPS (PoB2)")
        if character.get("dps_after") == 0 and (character.get("dps_before") or 0) > 0:
            warnings.insert(0, "Your main skill cannot use this item (PoB2: 0 DPS).")
    if "dps" in deltas:
        pct = deltas["dps"]["pct"]
        summary_parts.append(f"{'+' if pct > 0 else ''}{pct}% Weapon DPS")

    if char_pct is not None and abs(char_pct) >= _CHARACTER_DPS_THRESHOLD_PCT:
        verdict = "upgrade" if char_pct > 0 else "downgrade"
    elif "dps" in deltas and char_pct is None:
        pct = deltas["dps"]["pct"]
        if pct >= 3.0:
            verdict = "upgrade"
        elif pct <= -3.0:
            verdict = "downgrade"
    else:
        score = 0
        if hi_deltas.get("max_life", 0) >= 20:
            score += 1
        elif hi_deltas.get("max_life", 0) <= -20:
            score -= 1
        if res_deltas.get("total_elemental_res", 0) >= 15:
            score += 1
        elif res_deltas.get("total_elemental_res", 0) <= -15:
            score -= 1
        if hi_deltas.get("movement_speed", 0) >= 5:
            score += 1
        elif hi_deltas.get("movement_speed", 0) <= -5:
            score -= 1
        if sum(def_deltas.values()) >= 40:
            score += 1
        elif sum(def_deltas.values()) <= -40:
            score -= 1
        if score >= 1 and not warnings:
            verdict = "upgrade"
        elif score <= -1 or (warnings and score <= 0):
            verdict = "downgrade"

    if hi_deltas.get("max_life"):
        v = hi_deltas["max_life"]
        summary_parts.append(f"{'+' if v > 0 else ''}{v} Life")
    if res_deltas.get("total_elemental_res"):
        v = res_deltas["total_elemental_res"]
        summary_parts.append(f"{'+' if v > 0 else ''}{v}% Ele Res")
    if hi_deltas.get("movement_speed"):
        v = hi_deltas["movement_speed"]
        summary_parts.append(f"{'+' if v > 0 else ''}{v}% Move Speed")
    if warnings:
        summary_parts.append(warnings[0])

    slot_label = SLOT_LABELS.get(matched_slot or "", matched_slot or "Equipped")
    summary = (
        f"vs. {slot_label} ({equipped.get('name')}): " + " · ".join(summary_parts)
        if summary_parts
        else f"Compared against {slot_label} ({equipped.get('name')})."
    )

    return {
        "verdict": verdict,
        "matched_slot": matched_slot,
        "matched_slot_label": slot_label,
        "available_slots": [
            {"slot": s, "label": SLOT_LABELS.get(s, s)} for s in available_slots
        ],
        "candidate": candidate,
        "equipped": {
            "slot": matched_slot,
            "name": equipped.get("name"),
            "rarity": equipped.get("rarity"),
            "item_class": equipped.get("item_class"),
            "icon_url": equipped.get("icon_url") or "",
            "stats": equipped.get("stats") or [],
            "modifiers": equipped.get("modifiers") or [],
            "metrics": eq_metrics,
        },
        "deltas": deltas,
        "resistance_impact": res_impact,
        "warnings": warnings,
        "summary": summary,
    }
