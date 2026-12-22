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

# The PlayerStat names agent._format_pob_calculated_stats prints, with their place in pob_stats:
# (section, key, whether the summary leaves a 0 out)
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
    """The PlayerStat names the summary prints already."""
    if not summary_stats:
        return set()
    covered: set[str] = set()
    offence = summary_stats.get("offence") or {}
    if offence.get("dps_source") and offence.get("dps") is not None:
        covered.add(str(offence["dps_source"]))
    for name, (section, key, skip_if_zero) in _SUMMARY_COVERED_STATS.items():
        value = (summary_stats.get(section) or {}).get(key)
        if value is not None and not (skip_if_zero and value == 0):
            covered.add(name)
    return covered


class _Unused:
    """What the character does not use: printed in full, or (``compact``) only named, to be fetched when needed."""

    def __init__(self, compact: bool):
        self.compact = compact
        self.names: list[str] = []

    def add(self, out: list[str], name: str, *full: str) -> None:
        if self.compact:
            self.names.append(name)
        else:
            out.extend(full)


def _number(raw: Any) -> str:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return str(raw or "")
    return f"{round(value, 2):g}" if abs(value) < 100000 else f"{value:.0f}"


def _active(parent: ET.Element, tag: str, active_id: str | None) -> ET.Element | None:
    sets = parent.findall(tag)
    return next((s for s in sets if active_id and s.get("id") == active_id), sets[0] if sets else None)


def _calculated_stats(root: ET.Element, unused: _Unused, covered: set[str]) -> list[str]:
    """``covered``: the stats the summary prints already."""
    stats = [(p.get("stat") or "", _number(p.get("value"))) for p in root.findall("Build/PlayerStat") if p.get("stat")]
    if not stats:
        return []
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
    if zero:
        unused.add(out, f"Build: {len(zero)} zero-valued stats omitted", f"Zero: {', '.join(zero)}")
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


def _config(root: ET.Element, unused: _Unused) -> list[str]:
    config = root.find("Config")
    if config is None:
        return []
    out: list[str] = []
    active = _active(config, "ConfigSet", config.get("activeConfigSet"))
    for group in config.findall("ConfigSet") or [config]:
        if group is not active and group is not config:
            title = group.get("title") or group.get("id")
            unused.add(out, f"Config: inactive set '{title}'", f"- Other config set, not in use: {title}")
            continue
        if inputs := _config_values(group, "Input"):
            out.append(
                "- Set by the player (a quest reward set to false is NOT counted in the stats, "
                f"although the character may have it in game): {inputs}"
            )
        if defaults := _config_values(group, "Placeholder"):
            count = sum(1 for e in group.findall("Placeholder") if e.get("name"))
            unused.add(
                out,
                f"Config: {count} default placeholder values",
                f"- Defaults PoB2 assumes where nothing is set: {defaults}",
            )
        for block in group.findall("CustomModifierBlock"):
            mods = "; ".join(ln.strip() for ln in (block.text or "").splitlines() if ln.strip())
            if mods:
                off = "" if block.get("enabled", "true") == "true" else " (switched off)"
                out.append(f"- Custom modifiers{off}: {mods}")
    return ["\n### PoB2 Config tab", *out] if out else []


def _item_lines(text: str | None) -> list[str]:
    lines = [_ITEM_TAG_RE.sub("", ln).strip() for ln in (text or "").splitlines()]
    return [ln for ln in lines if ln and not ln.startswith(_ITEM_NOISE)]


def _items(root: ET.Element, unused: _Unused) -> list[str]:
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
    facts = [_item_facts(slot, by_id[iid]) for iid, slot in used.items() if len(by_id.get(iid) or []) > 1]
    if facts:
        out += ["\n### Equipped items: base and properties", *facts]
    _spare_items([lines for iid, lines in by_id.items() if iid not in used and lines], out, unused)
    for other in items_el.findall("ItemSet"):
        if other is active:
            continue
        title = other.get("title") or other.get("id")
        worn = [
            f"{s.get('name')}: {by_id[s.get('itemId')][1]}"
            for s in other.findall("Slot")
            if len(by_id.get(s.get("itemId")) or []) > 1
        ]
        unused.add(
            out,
            f"Items: inactive set '{title}' ({len(worn)} slots)",
            f"- Other item set, not in use ({title}): " + ("; ".join(worn) or "empty"),
        )
    return out


def _item_facts(slot: str, lines: list[str]) -> str:
    has_base = len(lines) > 2 and ":" not in lines[2] and lines[0].upper().endswith(("RARE", "UNIQUE"))
    props = [ln for ln in lines[2:] if _ITEM_FACT_RE.match(ln) or ln in ("Corrupted", "Mirrored")]
    return f"- {slot}: " + "; ".join([lines[1], *([lines[2]] if has_base else []), *props])


def _spare_items(spare: list[list[str]], out: list[str], unused: _Unused) -> None:
    if not spare:
        return
    names = [lines[1] if len(lines) > 1 else lines[0] for lines in spare]
    more = f", +{len(names) - 6} more" if len(names) > 6 else ""
    unused.add(
        out,
        f"Items: {len(spare)} unequipped ({', '.join(names[:6])}{more})",
        "\n### Items saved in PoB2 but NOT equipped (older imports included: the player may no longer own them)",
        *(
            f"- {name} ({lines[0].split(':')[-1].strip().title()}): " + "; ".join(lines[2:])
            for name, lines in zip(names, spare)
        ),
    )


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


def _skill_sets(root: ET.Element, unused: _Unused) -> list[str]:
    """Skill groups the summary does not show in full: switched off, or in another skill set."""
    skills_el = root.find("Skills")
    if skills_el is None:
        return []
    out: list[str] = []
    active = _active(skills_el, "SkillSet", skills_el.get("activeSkillSet"))
    for skill_set in skills_el.findall("SkillSet") or [skills_el]:
        groups = [(skill, gems) for skill in skill_set.findall("Skill") if (gems := skill.findall("Gem"))]
        if skill_set is active or skill_set is skills_el:
            out += _switched_off(groups)
        elif groups:
            title = skill_set.get("title") or skill_set.get("id")
            unused.add(
                out,
                f"Skills: inactive set '{title}' ({len(groups)} group(s), {sum(len(g) for _, g in groups)} gem(s))",
                *(f"- in skill set '{title}', not in use: " + ", ".join(map(_gem_text, gems)) for _, gems in groups),
            )
    return ["\n### Skills in PoB2 that are not in use", *out] if out else []


def _switched_off(groups: list[tuple[ET.Element, list[ET.Element]]]) -> list[str]:
    out = []
    for skill, gems in groups:
        off = skill.get("enabled") == "false"
        if off or any(g.get("enabled") == "false" for g in gems):
            out.append(f"- {'switched off' if off else 'some gems switched off'}: " + ", ".join(map(_gem_text, gems)))
    return out


def _skills(details: list[dict[str, Any]] | None, unused: _Unused) -> list[str]:
    if not details:
        return []
    out = ["\n### What each skill does (PoB2 calculates each one as if it were the main skill; do not add them up)"]
    effects: dict[str, str] = {}
    descriptions = 0  # left out in compact: the numbers are in the effects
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
            descriptions += bool(gem.get("description"))
            description = None if unused.compact else gem.get("description")
            text = " ".join(p for p in (description, "; ".join(gem.get("effects") or [])) if p)
            if text:
                effects.setdefault(f"{gem['name']} (Lv {gem.get('level')}{quality})", " ".join(text.split()))
    if effects:
        out.append("\n### What each equipped gem does, at its own level and quality")
        out += [f"- **{name}**: {text}" for name, text in effects.items()]
    if descriptions:
        unused.add(
            out,
            f"Skills: prose descriptions for {descriptions} gem slot(s) "
            "(numeric effects kept above; fetch full text via poe2_search_gems / poe2_wiki_page)",
        )
    return out


def _tree(root: ET.Element, unused: _Unused) -> list[str]:
    tree = root.find("Tree")
    if tree is None:
        return []
    active = tree.get("activeSpec") or "1"
    out: list[str] = []
    for number, spec in enumerate(tree.findall("Spec"), 1):
        if str(number) != active:
            nodes = [n for n in (spec.get("nodes") or "").split(",") if n]
            title = spec.get("title") or f"Tree {number}"
            unused.add(
                out,
                f"Tree: inactive spec '{title}' ({len(nodes)} nodes)",
                f"- {title}: {len(nodes)} nodes: {','.join(nodes)}",
            )
    return ["\n### Other passive trees saved in PoB2, not in use", *out] if out else []


def _notes(root: ET.Element, unused: _Unused) -> list[str]:
    notes = (root.findtext("Notes") or "").strip()
    limit = COMPACT_NOTES_CHARS if unused.compact else MAX_NOTES_CHARS
    if not notes:
        return []
    out = ["\n### Notes written in PoB2", notes]
    if len(notes) > limit:
        out[1] = notes[:limit] + f" ... [showing first {limit} of {len(notes)} chars: read full with pob-build --section Notes]"
        unused.add(out, f"Notes: full text ({len(notes)} chars)")
    return out


def build_details(
    xml_text: str,
    skills: list[dict[str, Any]] | None = None,
    build_id: str = "",
    *,
    compact: bool = False,
    summary_stats: dict[str, Any] | None = None,
) -> str:
    """The PoB2 data the build summary leaves out; ``skills`` is ``PobEngine.skill_details``.

    ``compact`` names what the character does not use (spare items, other sets, prose) instead of printing it,
    and leaves out the stats the summary already shows (``summary_stats``). Nothing in use gets lost.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return ""
    unused = _Unused(compact)
    lines = [
        *_calculated_stats(root, unused, _covered_stat_names(summary_stats) if compact else set()),
        *_skills(skills, unused),
        *_config(root, unused),
        *_items(root, unused),
        *_skill_sets(root, unused),
        *_tree(root, unused),
        *_notes(root, unused),
    ]
    if unused.names:
        ref = f"pob-build --id {build_id} --section <Section>" if build_id else "pob-build --section <Section>"
        lines += [f"\n### On-Demand PoB2 Sections (fetch with `{ref}`)", *(f"- {name}" for name in unused.names)]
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
