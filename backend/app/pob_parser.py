from __future__ import annotations

import base64
import re
import xml.etree.ElementTree as ET
import zlib
from typing import Any
from urllib.parse import urlparse

import httpx

from app.item_parser import parse_single_item
from app.mobalytics_parser import SLOT_LABELS_TR
from app.passive_tree import get_passive_tree

POB_SLOT_MAP: dict[str, str] = {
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


async def _resolve_raw_code(code_or_url: str) -> tuple[str, str]:
    """Resolve a pobb.in / pastebin URL or raw PoB2 base64 code into (raw_code, source_url)."""
    raw = code_or_url.strip()
    if raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower().replace("www.", "")
        fetch_url = raw
        if host == "pobb.in":
            path_id = parsed.path.strip("/").split("/")[0]
            if not path_id:
                raise ValueError("Geçersiz pobb.in linki.")
            fetch_url = f"https://pobb.in/{path_id}/raw"
        elif host == "pastebin.com" and "/raw/" not in parsed.path:
            path_id = parsed.path.strip("/").split("/")[-1]
            fetch_url = f"https://pastebin.com/raw/{path_id}"

        async with httpx.AsyncClient(
            timeout=20.0,
            follow_redirects=True,
            headers={"User-Agent": "PoE2BuildAssistant/1.0"},
        ) as client:
            resp = await client.get(fetch_url)
            resp.raise_for_status()
            return resp.text.strip(), raw

    return raw, ""


def decode_pob_xml(raw_code: str) -> str:
    """Decode a Path of Building 2 base64+zlib export string into raw XML."""
    compact = re.sub(r"\s+", "", raw_code.strip())
    if compact.startswith("<PathOfBuilding"):
        return raw_code.strip()

    # Standard PoB encoding uses URL-safe base64 (- and _)
    b64 = compact.replace("-", "+").replace("_", "/")
    pad = len(b64) % 4
    if pad:
        b64 += "=" * (4 - pad)

    try:
        compressed = base64.b64decode(b64)
        xml_bytes = zlib.decompress(compressed)
        return xml_bytes.decode("utf-8", errors="replace")
    except Exception as exc:
        raise ValueError(f"Geçersiz Path of Building 2 kodu: {exc}") from exc


def _parse_pob_item_block(raw_text: str) -> dict[str, Any]:
    """Parse PoB XML <Item> text into our standard item dict."""
    lines = [ln.strip() for ln in raw_text.strip().splitlines() if ln.strip()]
    rarity = "Rare"
    name = ""
    base_type = ""
    mods: list[str] = []
    stats: list[str] = []

    # Try our deterministic Ctrl+C parser first if it has section separators
    if "--------" in raw_text:
        parsed = parse_single_item(raw_text)
        if "error" not in parsed:
            rarity = parsed.get("rarity") or "Rare"
            name = parsed.get("name") or parsed.get("base_type") or "Item"
            base_type = parsed.get("base_type") or ""
            mods = parsed.get("mods") or []
            if parsed.get("dps"):
                d = parsed["dps"]
                stats.append(f"Total DPS: {d.get('total_dps')} (pDPS {d.get('physical_dps')} / eDPS {d.get('elemental_dps')})")
            for k, v in (parsed.get("defences") or {}).items():
                stats.append(f"{k.replace('_', ' ').title()}: {v}")
            return {
                "name": name,
                "base_type": base_type,
                "rarity": rarity,
                "is_unique": rarity.lower() == "unique",
                "stats": stats,
                "modifiers": mods[:12],
                "parsed_full": parsed,
            }

    # Standard PoB XML item format (no -------- separators)
    header_lines: list[str] = []
    in_mods = False
    meta_prefixes = (
        "Rarity:", "Unique ID:", "Item Level:", "Quality:", "Sockets:",
        "LevelReq:", "Implicits:", "Prefix:", "Suffix:", "Crafted:", "Armour:",
        "Evasion:", "Energy Shield:", "Physical Damage:", "Elemental Damage:",
        "Critical Hit Chance:", "Attacks per Second:", "Variant:", "Selected Variant:",
        "Has Alt Variant:", "League:", "Radius:",
    )

    for ln in lines:
        if ln.startswith("Rarity:"):
            rarity = ln.split(":", 1)[1].strip().title()
        elif ln.startswith(("Armour:", "Evasion:", "Energy Shield:", "Physical Damage:", "Elemental Damage:", "Critical Hit Chance:", "Attacks per Second:")):
            stats.append(ln)
            in_mods = True
        elif ln.startswith("Implicits:"):
            in_mods = True
        elif ln.startswith(meta_prefixes):
            continue
        elif not in_mods and len(header_lines) < 2:
            header_lines.append(ln)
        else:
            # Strip PoB tags like {crafted}, {range:0.5}
            clean_mod = re.sub(r"\{[^}]+\}", "", ln).strip()
            if clean_mod:
                mods.append(clean_mod)

    if len(header_lines) >= 2:
        name, base_type = header_lines[0], header_lines[1]
    elif len(header_lines) == 1:
        name = base_type = header_lines[0]
    else:
        name = "PoB Item"

    return {
        "name": name,
        "base_type": base_type,
        "rarity": rarity,
        "is_unique": rarity.lower() == "unique",
        "stats": stats[:6],
        "modifiers": mods[:12],
    }


def parse_pob_xml(xml_text: str, source_url: str = "") -> dict[str, Any]:
    """Parse PoB2 XML into the exact same visual build schema used by MobalyticsPaperdoll/Skills/Tree."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"PoB2 XML ayrıştırılamadı: {exc}") from exc

    build_el = root.find("Build")
    class_name = (build_el.attrib.get("className") if build_el is not None else "") or ""
    ascendancy = (build_el.attrib.get("ascendClassName") if build_el is not None else "") or ""
    level = (build_el.attrib.get("level") if build_el is not None else "") or ""
    if ascendancy.lower() in {"none", ""}:
        ascendancy = ""

    # 1. Parse Items & Active ItemSet slots
    items_by_id: dict[str, dict[str, Any]] = {}
    items_el = root.find("Items")
    if items_el is not None:
        for it_el in items_el.findall("Item"):
            iid = it_el.attrib.get("id")
            if iid and it_el.text:
                items_by_id[iid] = _parse_pob_item_block(it_el.text)

    equipped_items: list[dict[str, Any]] = []
    if items_el is not None:
        active_set_id = items_el.attrib.get("activeItemSet")
        item_sets = items_el.findall("ItemSet")
        target_set = None
        for iset in item_sets:
            if active_set_id and iset.attrib.get("id") == active_set_id:
                target_set = iset
                break
        if target_set is None and item_sets:
            target_set = item_sets[0]

        slot_parent = target_set if target_set is not None else items_el
        for slot_el in slot_parent.findall("Slot"):
            pob_slot = slot_el.attrib.get("name", "")
            iid = slot_el.attrib.get("itemId", "")
            mapped_slot = POB_SLOT_MAP.get(pob_slot)
            if not mapped_slot or not iid or iid == "0" or iid not in items_by_id:
                continue
            item_data = items_by_id[iid]
            equipped_items.append(
                {
                    "slot": mapped_slot,
                    "slot_label": SLOT_LABELS_TR.get(mapped_slot, pob_slot),
                    "name": item_data["name"],
                    "slug": item_data["name"].lower().replace(" ", "-"),
                    "item_class": item_data.get("base_type") or "",
                    "is_unique": item_data["is_unique"],
                    "rarity": item_data["rarity"],
                    "icon_url": "",
                    "stats": item_data.get("stats") or [],
                    "modifiers": item_data.get("modifiers") or [],
                    "runes": [],
                }
            )

    # 2. Parse Skills & Support Gems
    skills_out: list[dict[str, Any]] = []
    skills_el = root.find("Skills")
    if skills_el is not None:
        active_skill_set = skills_el.attrib.get("activeSkillSet")
        skill_sets = skills_el.findall("SkillSet")
        target_ss = None
        for ss in skill_sets:
            if active_skill_set and ss.attrib.get("id") == active_skill_set:
                target_ss = ss
                break
        if target_ss is None and skill_sets:
            target_ss = skill_sets[0]

        skill_parent = target_ss if target_ss is not None else skills_el
        for sk_el in skill_parent.findall("Skill"):
            if sk_el.attrib.get("enabled", "true").lower() == "false":
                continue
            gems = [
                g
                for g in sk_el.findall("Gem")
                if g.attrib.get("enabled", "true").lower() != "false"
            ]
            if not gems:
                continue

            active_name = ""
            supports: list[dict[str, str]] = []
            for idx, g in enumerate(gems):
                gname = (g.attrib.get("nameSpec") or g.attrib.get("skillId") or "").strip()
                if not gname:
                    continue
                is_support = (
                    "support" in (g.attrib.get("gemId") or "").lower()
                    or "support" in (g.attrib.get("skillId") or "").lower()
                    or (idx > 0 and bool(active_name))
                )
                if not active_name and not is_support:
                    active_name = gname
                else:
                    supports.append({"name": gname, "icon_url": ""})

            if not active_name and supports:
                active_name = supports.pop(0)["name"]
            if active_name:
                skills_out.append(
                    {
                        "name": active_name,
                        "icon_url": "",
                        "gem_icon_url": "",
                        "supports": supports,
                    }
                )

    # 3. Parse Passive Tree Selected Nodes & Resolve Against Local tree.json
    selected_ids: list[str] = []
    tree_el = root.find("Tree")
    if tree_el is not None:
        active_spec = int(tree_el.attrib.get("activeSpec") or 1)
        specs = tree_el.findall("Spec")
        spec = specs[active_spec - 1] if 0 < active_spec <= len(specs) else (specs[0] if specs else None)
        if spec is not None:
            raw_nodes = spec.attrib.get("nodes") or ""
            selected_ids = [n.strip() for n in raw_nodes.split(",") if n.strip().isdigit()]

    tree = get_passive_tree()
    keystones: list[dict[str, Any]] = []
    notables: list[dict[str, Any]] = []
    for nid in selected_ids:
        node = tree.nodes.get(nid)
        if not node:
            continue
        if node.get("isKeystone"):
            keystones.append({"id": nid, "name": node["name"], "stats": node.get("stats", [])})
        elif node.get("isNotable"):
            notables.append({"id": nid, "name": node["name"], "stats": node.get("stats", [])})

    # Notes
    notes_el = root.find("Notes")
    notes_text = (notes_el.text or "").strip()[:2000] if notes_el is not None else ""

    title_parts = [p for p in [ascendancy or class_name, skills_out[0]["name"] if skills_out else ""] if p]
    build_title = " ".join(title_parts) if title_parts else "PoB2 Karakteri"
    if level:
        build_title = f"{build_title} (Lv {level})"

    tags = [t for t in [class_name, ascendancy, f"Lv {level}" if level else "", "PoB2 Import"] if t]

    return {
        "url": source_url or f"pob2://{build_title.lower().replace(' ', '-')}",
        "title": build_title,
        "author": "PoB2 Import",
        "tags": tags,
        "guide_notes": notes_text,
        "class_name": class_name,
        "ascendancy": ascendancy,
        "level": level,
        "variants": [
            {
                "id": "pob-main",
                "title": "PoB2 Karakteri",
                "items": equipped_items,
                "skills": skills_out,
                "gem_requirements": {},
                "passives": {
                    "total_selected": len(selected_ids),
                    "selected_ids": selected_ids,
                    "keystones": keystones,
                    "notables": notables[:40],
                },
            }
        ],
    }


async def import_pob2_build(code_or_url: str) -> dict[str, Any]:
    raw_code, source_url = await _resolve_raw_code(code_or_url)
    xml_text = decode_pob_xml(raw_code)
    return parse_pob_xml(xml_text, source_url=source_url)
