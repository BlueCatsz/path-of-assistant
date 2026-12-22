"""Everything a PoB2 build holds beyond the short build summary, for the chat model.

``build_details`` writes what the summary leaves out: every calculated stat, what each skill deals,
what its gems do, the Config tab, items that are in PoB2 but not equipped, the other item / skill /
tree sets and the notes. ``build_section`` gives the raw PoB2 file part by part, so nothing in it is
out of reach.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

MAX_NOTES_CHARS = 12000
COMPACT_NOTES_CHARS = 1500
BUILD_ID_RE = re.compile(r"^[0-9a-f]{40}$")
_ITEM_TAG_RE = re.compile(r"\{[^}]*\}")
_ITEM_FACT_RE = re.compile(r"^(Item Level|Quality|Sockets|Catalyst\w*|Radius|Limited to): ")
# Bookkeeping lines of an item that say nothing about the character
_ITEM_NOISE = ("Unique ID:", "Implicits:", "Prefix:", "Suffix:", "Crafted:", "Selected Variant:", "LevelReq:", "Rune: None")

# Exact PlayerStat keys emitted verbatim by agent._format_pob_calculated_stats, paired with
# their (section, key, skip_if_zero) location in pob_stats so we only deduplicate values
# that are genuinely already printed in the summary above.
_SUMMARY_COVERED_STATS: dict[str, tuple[str, str, bool]] = {
    "Speed": ("offence", "speed", False),
    "CritChance": ("offence", "crit_chance", False),
    "CritMultiplier": ("offence", "crit_multiplier", False),
    "HitChance": ("offence", "hit_chance", False),
    "Life": ("defence", "life", True),
    "EnergyShield": ("defence", "energy_shield", True),
    "Mana": ("defence", "mana", True),
    "Spirit": ("defence", "spirit", True),
    "Armour": ("defence", "armour", True),
    "Evasion": ("defence", "evasion", True),
    "BlockChance": ("defence", "block_chance", True),
    "TotalEHP": ("defence", "ehp", True),
    "FireResist": ("resistances", "fire", False),
    "FireResistOverCap": ("resistances", "fire_overcap", True),
    "ColdResist": ("resistances", "cold", False),
    "ColdResistOverCap": ("resistances", "cold_overcap", True),
    "LightningResist": ("resistances", "lightning", False),
    "LightningResistOverCap": ("resistances", "lightning_overcap", True),
    "ChaosResist": ("resistances", "chaos", False),
    "ChaosResistOverCap": ("resistances", "chaos_overcap", True),
    "Str": ("attributes", "str", False),
    "Dex": ("attributes", "dex", False),
    "Int": ("attributes", "int", False),
}


def _covered_stat_names(summary_stats: dict[str, Any] | None) -> set[str]:
    """Return PlayerStat keys guaranteed to be emitted already by the compact summary."""
    if not isinstance(summary_stats, dict):
        return set()
    covered: set[str] = set()
    off = summary_stats.get("offence") or {}
    dps_src = str(off.get("dps_source") or "")
    if dps_src and off.get("dps") is not None:
        covered.add(dps_src)
    for stat_name, (section, key, skip_if_zero) in _SUMMARY_COVERED_STATS.items():
        val = (summary_stats.get(section) or {}).get(key)
        if val is None:
            continue
        if skip_if_zero and val == 0:
            continue
        covered.add(stat_name)
    return covered


def _number(raw: Any) -> str:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return str(raw or "")
    return f"{round(value, 2):g}" if abs(value) < 100000 else f"{value:.0f}"


def _active(parent: ET.Element, tag: str, active_id: str | None) -> ET.Element | None:
    sets = parent.findall(tag)
    return next((s for s in sets if active_id and s.get("id") == active_id), sets[0] if sets else None)


def _calculated_stats(
    root: ET.Element,
    *,
    compact: bool = False,
    summary_stats: dict[str, Any] | None = None,
    on_demand: list[str] | None = None,
) -> list[str]:
    stats = [(p.get("stat") or "", _number(p.get("value"))) for p in root.findall("Build/PlayerStat") if p.get("stat")]
    if not stats:
        return []
    covered = _covered_stat_names(summary_stats) if compact else set()
    nonzero = [(name, value) for name, value in stats if value not in ("0", "-0") and name not in covered]
    zero = [name for name, value in stats if value in ("0", "-0")]
    out: list[str] = []
    if nonzero:
        heading = (
            "\n### Additional calculated PoB2 stats (non-zero, beyond summary above)"
            if covered
            else "\n### Every stat PoB2 calculated (main skill selected in PoB2)"
        )
        out.extend([heading, ", ".join(f"{name}={value}" for name, value in nonzero)])
    if zero and not compact:
        out.append(f"Zero: {', '.join(zero)}")
    elif zero and compact and on_demand is not None:
        on_demand.append(f"Build: {len(zero)} zero-valued stats omitted")
    for buffs in root.findall("Build/Buffs"):
        lists = [f"{key.removesuffix('List')}: {value}" for key, value in buffs.attrib.items() if value]
        if lists:
            out.append("Active in the calculation: " + "; ".join(lists))
    return out


def _config_values(group: ET.Element, tag: str) -> str:
    return ", ".join(
        f"{e.get('name')}={e.get('boolean') or e.get('number') or e.get('string')}"
        for e in group.findall(tag)
        if e.get("name")
    )


def _config(
    root: ET.Element,
    *,
    compact: bool = False,
    on_demand: list[str] | None = None,
) -> list[str]:
    config = root.find("Config")
    if config is None:
        return []
    out: list[str] = []
    active = _active(config, "ConfigSet", config.get("activeConfigSet"))
    for group in config.findall("ConfigSet") or [config]:
        if group is not active and group is not config:
            if compact and on_demand is not None:
                on_demand.append(f"Config: inactive set '{group.get('title') or group.get('id')}'")
            else:
                out.append(f"- Other config set, not in use: {group.get('title') or group.get('id')}")
            continue
        if inputs := _config_values(group, "Input"):
            out.append(
                "- Set by the player (a quest reward set to false is NOT counted in the stats, "
                f"although the character may have it in game): {inputs}"
            )
        if defaults := _config_values(group, "Placeholder"):
            if compact and on_demand is not None:
                count = len([e for e in group.findall("Placeholder") if e.get("name")])
                on_demand.append(f"Config: {count} default placeholder values")
            else:
                out.append(f"- Defaults PoB2 assumes where nothing is set: {defaults}")
        for block in group.findall("CustomModifierBlock"):
            mods = "; ".join(ln.strip() for ln in (block.text or "").splitlines() if ln.strip())
            if mods:
                off = "" if block.get("enabled", "true") == "true" else " (switched off)"
                out.append(f"- Custom modifiers{off}: {mods}")
    return ["\n### PoB2 Config tab", *out] if out else []


def _item_lines(text: str | None) -> list[str]:
    lines = [_ITEM_TAG_RE.sub("", ln).strip() for ln in (text or "").splitlines()]
    return [ln for ln in lines if ln and not ln.startswith(_ITEM_NOISE)]


def _items(
    root: ET.Element,
    *,
    compact: bool = False,
    on_demand: list[str] | None = None,
) -> list[str]:
    items_el = root.find("Items")
    if items_el is None:
        return []
    by_id = {i.get("id"): _item_lines(i.text) for i in items_el.findall("Item")}
    active = _active(items_el, "ItemSet", items_el.get("activeItemSet"))
    used = {s.get("itemId"): s.get("name") or "" for s in (items_el if active is None else active).findall("Slot")}
    for socket in root.findall("Tree/Spec/Sockets/Socket"):
        used.setdefault(socket.get("itemId"), "Jewel socket")

    out: list[str] = []
    # The gear list has the mods; base type, item level, quality and the like are only here
    facts = []
    for iid, slot in used.items():
        lines = by_id.get(iid)
        if not lines or len(lines) < 2:
            continue
        has_base = len(lines) > 2 and ":" not in lines[2] and lines[0].upper().endswith(("RARE", "UNIQUE"))
        props = [ln for ln in lines[2:] if _ITEM_FACT_RE.match(ln) or ln in ("Corrupted", "Mirrored")]
        facts.append(f"- {slot}: " + "; ".join([lines[1], *([lines[2]] if has_base else []), *props]))
    if facts:
        out += ["\n### Equipped items: base and properties", *facts]

    spare = [lines for iid, lines in by_id.items() if iid not in used and lines]
    if spare:
        if compact and on_demand is not None:
            names = [lines[1] if len(lines) > 1 else lines[0] for lines in spare]
            preview = ", ".join(names[:6]) + (f", +{len(names) - 6} more" if len(names) > 6 else "")
            on_demand.append(f"Items: {len(spare)} unequipped ({preview})")
        else:
            out.append(
                "\n### Items saved in PoB2 but NOT equipped "
                "(older imports included: the player may no longer own them)"
            )
            for lines in spare:
                rarity = lines[0].split(":")[-1].strip().title()
                out.append(f"- {lines[1] if len(lines) > 1 else lines[0]} ({rarity}): " + "; ".join(lines[2:]))
    for other in items_el.findall("ItemSet"):
        if other is active:
            continue
        title = other.get("title") or other.get("id")
        if compact and on_demand is not None:
            slot_count = len([s for s in other.findall("Slot") if len(by_id.get(s.get("itemId")) or []) > 1])
            on_demand.append(f"Items: inactive set '{title}' ({slot_count} slots)")
        else:
            worn = [
                f"{s.get('name')}: {by_id[s.get('itemId')][1]}"
                for s in other.findall("Slot")
                if len(by_id.get(s.get("itemId")) or []) > 1
            ]
            out.append(f"- Other item set, not in use ({title}): " + ("; ".join(worn) or "empty"))
    return out


def _gem_text(gem: ET.Element) -> str:
    name = gem.get("nameSpec") or gem.get("skillId") or "?"
    bits = [f"Lv {gem.get('level')}"] if gem.get("level") not in (None, "nil") else []
    if gem.get("quality") not in (None, "nil", "0"):
        bits.append(f"{gem.get('quality')}% quality")
    if gem.get("corrupted") == "true":
        bits.append("corrupted")
    if gem.get("enabled") == "false":
        bits.append("switched off")
    return f"{name} ({', '.join(bits)})" if bits else name


def _skill_sets(
    root: ET.Element,
    *,
    compact: bool = False,
    on_demand: list[str] | None = None,
) -> list[str]:
    """Skill groups the summary does not show in full: switched off, or in another skill set."""
    skills_el = root.find("Skills")
    if skills_el is None:
        return []
    out: list[str] = []
    active = _active(skills_el, "SkillSet", skills_el.get("activeSkillSet"))
    for group in skills_el.findall("SkillSet") or [skills_el]:
        in_use = group is active or group is skills_el
        if not in_use and compact and on_demand is not None:
            groups = [s for s in group.findall("Skill") if s.findall("Gem")]
            if groups:
                gem_count = sum(len(s.findall("Gem")) for s in groups)
                on_demand.append(
                    f"Skills: inactive set '{group.get('title') or group.get('id')}' "
                    f"({len(groups)} group(s), {gem_count} gem(s))"
                )
            continue
        for skill in group.findall("Skill"):
            gems = skill.findall("Gem")
            off = skill.get("enabled") == "false"
            if not gems or (in_use and not off and all(g.get("enabled") != "false" for g in gems)):
                continue
            if not in_use:
                where = f"in skill set '{group.get('title') or group.get('id')}', not in use"
            else:
                where = "switched off" if off else "some gems switched off"
            out.append(f"- {where}: " + ", ".join(_gem_text(g) for g in gems))
    return ["\n### Skills in PoB2 that are not in use", *out] if out else []


def _skills(
    details: list[dict[str, Any]] | None,
    *,
    compact: bool = False,
    on_demand: list[str] | None = None,
) -> list[str]:
    if not details:
        return []
    out = ["\n### What each skill does (PoB2 calculates each one as if it were the main skill; do not add them up)"]
    effects: dict[str, str] = {}
    omitted_descs = 0
    for skill in details:
        gems = [g for g in skill.get("gems") or [] if g.get("name")]
        if not gems:
            continue
        stats = ", ".join(f"{k}={_number(v)}" for k, v in (skill.get("stats") or {}).items())
        main = " [main skill in PoB2]" if skill.get("main") else ""
        off = "" if skill.get("enabled") else " [switched off]"
        out.append(f"- **{' + '.join(str(g['name']) for g in gems)}**{main}{off}: {stats or 'no stats calculated'}")
        for gem in gems:
            # The same support in several skills is explained once
            quality = f", {gem['quality']}% quality" if gem.get("quality") else ""
            # In compact mode, keep 100% of numeric gem effects inline and move prose descriptions
            # behind on-demand lookups so zero mechanics are lost while cutting boilerplate.
            parts = ("; ".join(gem.get("effects") or []),) if compact else (gem.get("description"), "; ".join(gem.get("effects") or []))
            text = " ".join(p for p in parts if p)
            if text:
                effects.setdefault(f"{gem['name']} (Lv {gem.get('level')}{quality})", " ".join(text.split()))
            if compact and gem.get("description"):
                omitted_descs += 1
    if effects:
        out.append("\n### What each equipped gem does, at its own level and quality")
        out += [f"- **{name}**: {text}" for name, text in effects.items()]
    if compact and omitted_descs and on_demand is not None:
        on_demand.append(
            f"Skills: prose descriptions for {omitted_descs} gem slot(s) "
            "(numeric effects kept above; fetch full text via poe2_search_gems / poe2_wiki_page)"
        )
    return out


def _tree(
    root: ET.Element,
    *,
    compact: bool = False,
    on_demand: list[str] | None = None,
) -> list[str]:
    tree = root.find("Tree")
    if tree is None:
        return []
    active = tree.get("activeSpec") or "1"
    out = []
    for number, spec in enumerate(tree.findall("Spec"), 1):
        if str(number) != active:
            nodes = [n for n in (spec.get("nodes") or "").split(",") if n]
            title = spec.get("title") or f"Tree {number}"
            if compact and on_demand is not None:
                on_demand.append(f"Tree: inactive spec '{title}' ({len(nodes)} nodes)")
            else:
                out.append(f"- {title}: {len(nodes)} nodes: {','.join(nodes)}")
    return ["\n### Other passive trees saved in PoB2, not in use", *out] if out else []


def build_details(
    xml_text: str,
    skills: list[dict[str, Any]] | None = None,
    build_id: str = "",
    *,
    compact: bool = False,
    summary_stats: dict[str, Any] | None = None,
) -> str:
    """The PoB2 data the build summary leaves out; ``skills`` is ``PobEngine.skill_details``.

    When ``compact=True``, stats already emitted verbatim in ``summary_stats`` are deduplicated
    and inactive/unequipped sections are summarized as an on-demand ``pob-build`` index without
    losing any active character mechanics.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return ""
    on_demand: list[str] = []
    lines = [
        *_calculated_stats(root, compact=compact, summary_stats=summary_stats, on_demand=on_demand),
        *_skills(skills, compact=compact, on_demand=on_demand),
        *_config(root, compact=compact, on_demand=on_demand),
        *_items(root, compact=compact, on_demand=on_demand),
        *_skill_sets(root, compact=compact, on_demand=on_demand),
        *_tree(root, compact=compact, on_demand=on_demand),
    ]
    notes_limit = COMPACT_NOTES_CHARS if compact else MAX_NOTES_CHARS
    if notes := (root.findtext("Notes") or "").strip():
        if len(notes) > notes_limit:
            cut = f" ... [showing first {notes_limit} of {len(notes)} chars: read full with pob-build --section Notes]"
            if compact:
                on_demand.append(f"Notes: full text ({len(notes)} chars)")
        else:
            cut = ""
        lines += ["\n### Notes written in PoB2", notes[:notes_limit] + cut]
    if compact and on_demand:
        ref = f"pob-build --id {build_id} --section <Section>" if build_id else "pob-build --section <Section>"
        lines.append(f"\n### On-Demand PoB2 Sections (fetch with `{ref}`)")
        lines.extend(f"- {entry}" for entry in on_demand)
    imported = root.find("Import")
    if imported is not None and imported.get("lastLeague"):
        lines.append(f"\n- **League of the imported character:** {imported.get('lastLeague')}")
    if build_id:
        lines.append(f"- **PoB2 build id** (for `pob-build --id`, the raw PoB2 file): {build_id}")
    return "\n".join(lines).strip()


def stored_build_xml(build_id: str) -> tuple[str, dict[str, Any] | None]:
    """The PoB2 XML stored under a build id, or an error result."""
    from app import pob_parser

    build_id = (build_id or "").strip().lower()
    if not BUILD_ID_RE.match(build_id):
        return "", {"error": "Copy the build id from the 'PoB2 build id' line of the build context."}
    try:
        return (pob_parser.BUILD_XML_CACHE_DIR / f"{build_id}.xml").read_text(encoding="utf-8", errors="replace"), None
    except OSError:
        return "", {"error": "That PoB2 build is not stored here."}


def build_section(build_id: str, section: str | None = None) -> dict[str, Any]:
    """One top-level part of a stored PoB2 build file as it is, or the list of parts."""
    xml_text, error = stored_build_xml(build_id)
    if error:
        return error
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return {"error": "That PoB2 build is not stored here."}
    parts = {el.tag: ET.tostring(el, encoding="unicode").strip() for el in root}
    if not section:
        return {"sections": {name: len(text) for name, text in parts.items()}}
    wanted = next((name for name in parts if name.lower() == section.strip().lower()), None)
    if not wanted:
        return {"error": f"No section '{section}'.", "sections": list(parts)}
    return {"section": wanted, "xml": parts[wanted]}
