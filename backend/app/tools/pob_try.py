"""Chat tool: PoB2's before and after for anything the model wants to change in a build.

``try_items`` compares items one by one: the same item with another rune, one from a screenshot, one
the user describes. ``what_if`` puts any mix of changes on one copy of the build: gems, new skills,
passives (also for one weapon set), minions, items and mods, measured with the main skill and the Config options the model names. Nothing is stored: the
player's PoB2 save and the build in the chat stay as they are.
"""

from __future__ import annotations

import re
from typing import Any

from app.build_limits import attribute_breaks, spirit_breaks
from app.item_compare import _paperdoll_slot_in_use, character_impact_from_pob, normalise_slot
from app.item_translate import is_english_item, translate_item_offline
from app.passive_respec import _changes, pct
from app.pob_engine import pob_engine
from app.tools.passive_respec_tool import stored_build_xml

MAX_ITEMS = 20
MAX_CHANGED_STATS = 6

_GEM_VALUE_RE = re.compile(r"\s+(level|quality)\s+(\d+)$", re.IGNORECASE)
# Side bar stats without which a condition of PoB2's Config cannot come from the build itself
_CONDITION_SOURCES = {
    "Freeze Buildup": "conditionEnemyFrozen", "Shock Chance": "conditionEnemyShocked", "Ignite Chance": "conditionEnemyIgnited",
    "Electrocute Buildup": "conditionEnemyElectrocuted", "Bleed Chance": "conditionEnemyBleeding",
    "Poison Chance": "conditionEnemyPoisoned",
}
GEM_FORMAT = (
    "Write a gem change as '<skill>: <old gem> -> <new gem>', '<skill>: + <gem>', '<skill>: - <gem>' or "
    "'<skill>: <gem> level 21 quality 20'. A skill the build does not have: 'new: <skill gem> level 20 + <support> + <support>'."
)
MINION_FORMAT = "Write a minion as '<skill> -> <minion>' or '<skill> -> <minion> using <its attack>'."

_HOW_TO_REPORT = "Say in plain words what changes, and breaks and warnings if there are any. Do not list settings or side stats."
# What DPS already says, or too small to notice
_SIDE_STAT_NOISE = re.compile(r"DPS|^Average |Leech")
_NOTICEABLE_PCT = 5.0


def _english_item(raw_item: str) -> str | None:
    # A literal \n works as a line break in every shell
    text = raw_item.replace("\\r", "").replace("\\n", "\n").strip()
    if is_english_item(text):
        return text
    offline = translate_item_offline(text)
    return offline["text"] if offline.get("ok") else None


_NOT_ENGLISH = "The item is not in English and could not be translated: write its mods in English."


def _try_item(build_xml: str, raw_item: str, slot: str | None) -> dict[str, Any]:
    text = _english_item(raw_item)
    if text is None:
        return {"ok": False, "message": _NOT_ENGLISH}
    calc = pob_engine.compare_item(build_xml, text)
    if not calc:
        return {"ok": False, "message": str(pob_engine.last_error or "PoB2 could not calculate this item.")}
    results = []
    for entry in calc.get("slots") or []:
        paperdoll = _paperdoll_slot_in_use(entry.get("slot"))
        if slot and paperdoll != slot:
            continue
        impact = character_impact_from_pob(calc, paperdoll)
        if impact:
            results.append({"replaces": entry.get("equipped"), **impact})
    if not results:
        return {"ok": False, "item": calc.get("item"), "message": "PoB2 cannot put this item in that slot of this build."}
    return {"ok": True, "item": calc.get("item"), "slots": results}


def try_items(build: str, items: list[str], slot: str | None = None) -> dict[str, Any]:
    """What each of ``items`` does to the stored ``build`` in every slot it fits, or only in ``slot``."""
    build_xml, error = stored_build_xml(build)
    if error:
        return error
    wanted = normalise_slot(slot) if slot else None
    if slot and not wanted:
        return {"ok": False, "error": "unknown_slot", "message": f"PoB2 has no equipment slot named '{slot}'."}
    try:
        return {"ok": True, "results": [_try_item(build_xml, item, wanted) for item in items[:MAX_ITEMS]]}
    finally:
        pob_engine.shutdown()


def _gem_values(text: str) -> tuple[str, dict[str, int]]:
    """``Spark level 21 quality 20`` as the name and ``{level, quality}``."""
    values: dict[str, int] = {}
    while match := _GEM_VALUE_RE.search(text):
        values[match[1].lower()] = int(match[2])
        text = text[: match.start()].strip()
    return text, values


def parse_gem_change(text: str) -> dict[str, Any]:
    """``<skill>: <old> -> <new>`` and its short forms as the engine's ``{skill, remove, add, level, quality}``,
    ``new: <skill gem> + <support>`` as ``{new: [{name, level, quality}, ...]}``."""
    # From the right: a spectre's or companion's name has a colon of its own
    skill, separator, change = text.strip().rpartition(": ")
    if skill.strip().lower() == "new":
        gems = [_gem_values(part.strip()) for part in re.split(r"\s\+(?:\s|$)", change)]
        if not all(name and "->" not in name for name, _ in gems):
            raise ValueError(f"'{text}' is not a new skill. {GEM_FORMAT}")
        return {"new": [{"name": name, **values} for name, values in gems]}
    change, values = _gem_values(change.strip())
    out: dict[str, Any] = {"skill": skill.strip()}
    if "->" in change:
        out["remove"], out["add"] = (part.strip() for part in change.split("->", 1))
    elif change.startswith("-"):
        out["remove"] = change[1:].strip()
    elif change.startswith("+") or values:
        out["add"] = change.removeprefix("+").strip()
    if not separator or not skill.strip() or not all(out.values()) or len(out) == 1 or (values and "add" not in out):
        raise ValueError(f"'{text}' is not a gem change. {GEM_FORMAT}")
    return out | values


def parse_minion(text: str) -> dict[str, str]:
    skill, separator, minion = (part.strip() for part in text.partition("->"))
    minion, _, attack = (part.strip() for part in minion.partition(" using "))
    if not separator or not skill or not minion:
        raise ValueError(f"'{text}' is not a minion. {MINION_FORMAT}")
    return {"skill": skill, "minion": minion, **({"using": attack} if attack else {})}


def _parse_config(text: str) -> dict[str, str]:
    name, separator, value = text.partition("=")
    if not separator or not name.strip() or not value.strip():
        raise ValueError(f"'{text}' is not a Config option. Write it as 'conditionEnemyFrozen=false'.")
    return {"name": name.strip(), "value": value.strip()}


def _limits_broken(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """What the character can no longer do, or takes more damage from, after the change."""
    def num(stats: dict[str, Any], key: str) -> float:
        return float(stats.get(key) or 0)

    out = []
    for element in ("Fire", "Cold", "Lightning", "Chaos"):
        key = f"{element}Resist"
        if num(after, key) < num(before, key) and key not in (after.get("IgnoredResists") or []):
            out.append(f"{element} Resistance falls from {num(before, key):g}% to {num(after, key):g}%.")
    return out + attribute_breaks(before, after) + spirit_breaks(before, after)


def _worn_items(items: list[str], slots: list[str]) -> list[dict[str, str]]:
    """The items to put on together, each in its slot when one is named."""
    texts = [_english_item(item) for item in items[:MAX_ITEMS]]
    if None in texts:
        raise ValueError(_NOT_ENGLISH)
    return [{"item": text, **({"slot": slots[i]} if i < len(slots) else {})} for i, text in enumerate(texts)]


def what_if(
    build: str,
    *,
    main_skill: str | None = None,
    skill_part: str | None = None,
    skill_stages: int | None = None,
    config: list[str] | None = None,
    gems: list[str] | None = None,
    add_passives: list[str] | None = None,
    remove_passives: list[str] | None = None,
    attribute: str | None = None,
    minions: list[str] | None = None,
    items: list[str] | None = None,
    slots: list[str] | None = None,
    mods: list[str] | None = None,
) -> dict[str, Any]:
    """One before/after of the stored ``build`` with every change together.

    A named main skill applies to both sides, and so does the Config when something else changes too. Alone,
    each of them is what is tested. A main skill that ``gems`` adds can only be measured after the change.
    """
    build_xml, error = stored_build_xml(build)
    if error:
        return error
    try:
        setup = {
            "main_skill": main_skill, "skill_part": skill_part, "skill_stages": skill_stages,
            "config": [_parse_config(text) for text in config or []],
        }
        changes: dict[str, Any] = {
            "gems": [parse_gem_change(text) for text in gems or []],
            "items": _worn_items(items or [], slots or []),
            "mods": [mod.strip() for mod in mods or [] if mod.strip()],
        }
        if minions:
            changes["minions"] = [parse_minion(text) for text in minions]
    except ValueError as exc:
        return {"ok": False, "error": "bad_request", "message": str(exc)}
    if add_passives or remove_passives:
        changes["passives"] = {"add": add_passives or [], "remove": remove_passives or [], "attribute": attribute}
    result = pob_engine.what_if(build_xml, {k: v for k, v in setup.items() if v}, changes)
    if not result:
        message = str(pob_engine.last_error or "PoB2 could not calculate this change.")
        return {"ok": False, "error": "refused", "message": message}
    return _report(result, measures_one_skill=bool(main_skill))


def try_support_swap(build_xml: str, skill: str, old: str, new: str) -> dict[str, Any]:
    """The support gem ``old`` of ``skill`` replaced by ``new``, for a button in the app: no AI is asked.

    Measures the damage of that skill, or the build as saved when the skill itself deals none (an aura, a mark).
    """
    changes = {"gems": [{"skill": skill, "remove": old, "add": new}], "items": [], "mods": []}
    report = None
    for setup in ({"main_skill": skill}, {}):
        result = pob_engine.what_if(build_xml, setup, changes)
        if result:
            report = _report(result, measures_one_skill=bool(setup))
            if report["dps_before"] or report["dps_after"]:
                break
    return _for_a_button(report)


def try_passive(build_xml: str, passive_id: str, *, refund: bool) -> dict[str, Any]:
    """One passive taken or refunded, for a button in the app. ``points`` also counts the way to it, or those behind it."""
    result = pob_engine.what_if(build_xml, {}, {
        "gems": [], "items": [], "mods": [], "passives": {"add": [], "remove": [], "remove" if refund else "add": [passive_id]},
    })
    answer = _for_a_button(_report(result, measures_one_skill=False) if result else None)
    return {**answer, "points": result["passive_points"]} if result else answer


def _for_a_button(report: dict[str, Any] | None) -> dict[str, Any]:
    """The part of a report that a person sees, without the advice for the AI."""
    if report is None:
        return {"ok": False, "message": str(pob_engine.last_error or "PoB2 could not calculate this change.")}
    keys = ("dps_of", "dps_before", "dps_after", "dps_pct", "ehp_before", "ehp_after", "ehp_pct", "breaks", "other_stats")
    return {"ok": True, **{key: report[key] for key in keys}, "warnings": [for_a_person(warning) for warning in report["warnings"]]}


def for_a_person(warning: str) -> str:
    """A warning without the command for the AI that may stand after its colon."""
    return re.sub(r": run again with --.*$", ".", warning)


def _is_noticeable(row: dict[str, Any]) -> bool:
    before, after = abs(row["before"]), abs(row["after"])
    return not _SIDE_STAT_NOISE.search(row["label"]) and abs(after - before) * 100 >= _NOTICEABLE_PCT * max(before, after)


def _unfair_comparison(result: dict[str, Any], rows: list[dict[str, Any]], *, full_dps: bool) -> list[str]:
    """Why the two sides cannot simply be compared."""
    before, after = result["before"], result["after"]
    out = []
    if before["main_skill"] != after["main_skill"] and not full_dps:
        out.append(f"PoB2 measured {before['main_skill']} before and {after['main_skill']} after: not the same skill.")
    for row in rows:
        condition = _CONDITION_SOURCES.get(row["label"])
        if condition and not row["after"] and any(used.startswith(condition + " ") for used in result["config"]):
            out.append(
                f"{row['label']} falls to 0, but the Config still counts {condition}. Unless another skill keeps it up, "
                f"the real number is lower: run again with --config {condition}=false."
            )
    return out


def _report(result: dict[str, Any], *, measures_one_skill: bool) -> dict[str, Any]:
    saved, before, after = result["saved"], result["before"], result["after"]
    full_dps = not measures_one_skill and before["dps_stat"] == "FullDPS"

    def dps(side: dict[str, Any]) -> float:
        stats = side["stats"]
        return float(stats.get("FullDPS") if full_dps else stats.get("CombinedDPS") or stats.get("MinionDPS") or 0)

    def ehp(side: dict[str, Any]) -> float:
        return float(side["stats"].get("TotalEHP") or 0)

    rows = _changes(before["rows"], after["rows"], {"FullDPS", "CombinedDPS", "TotalEHP"})
    warnings = [*result["warnings"], *_unfair_comparison(result, rows, full_dps=full_dps)]
    if not rows and dps(before) == dps(after) and ehp(before) == ehp(after):
        warnings.append("PoB2 shows no change at all: the condition may be off in its Config, or it does not affect this skill.")
    out: dict[str, Any] = {
        "ok": True,
        "tested": result["changes"],
        "dps_of": "Full DPS" if full_dps else after["main_skill"],
        "dps_before": round(dps(before)), "dps_after": round(dps(after)), "dps_pct": round(pct(dps(before), dps(after)), 1),
        "ehp_before": round(ehp(before)), "ehp_after": round(ehp(after)), "ehp_pct": round(pct(ehp(before), ehp(after)), 1),
        "breaks": _limits_broken(before["stats"], after["stats"]),
        "other_stats": [row for row in rows if _is_noticeable(row)][:MAX_CHANGED_STATS],
        "warnings": warnings,
        "how_to_report": _HOW_TO_REPORT,
    }
    if after.get("parts"):
        out["skill_part"], out["skill_parts"] = after.get("part"), after["parts"]
    if after.get("minion"):
        out["minion"] = after["minion"]
    if result["setup"]:
        out["measured_with"] = result["setup"]
        out["as_saved"] = {"dps_of": saved["main_skill"], "dps": round(dps(saved)), "ehp": round(ehp(saved))}
    return out
