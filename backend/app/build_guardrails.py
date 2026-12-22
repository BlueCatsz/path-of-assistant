"""Deterministic checks of a build's health and of how far it is from its guide.

Computes unambiguous checks in Python (never LLM guesswork) from the PoB2 stats stored on
``loaded_build`` and, when attached, the active stage of the guide (``app.build_guide.guide_view``).
The result goes into the protected part of the build context, so the AI stays with the chosen build.

Note: PoE 2's Build Planner ``.build`` files carry gear slots and skills but no passive node IDs, so
passive-tree drift is not made up here.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from app.build_guide import guide_view

ELEMENTAL_RES_CAP = 75
ELEMENTAL_OVERCAP_TARGET = 15
MAX_LISTED_WARNINGS = 16
MAX_LISTED_STATS = 3

# "Lightning Resistance does not affect Lightning damage taken" (Doryani's Prototype)
_IGNORED_RES_RE = re.compile(r"\b(fire|cold|lightning|chaos) resistance does not affect \1 damage taken", re.I)
_ENEMY_RES_EQUAL_RE = re.compile(r"\benemies in your presence have (\w+) resistance equal to yours", re.I)

_ELEMENTS = ("fire", "cold", "lightning")
_RESOURCES = {"spirit_unreserved": "Spirit", "mana_unreserved": "Mana", "life_unreserved": "Life"}
_SEVERITIES = ("critical", "warning", "info")

Warning = dict[str, str]


def _warning(severity: str, message: str) -> Warning:
    return {"severity": severity, "message": message}


def _part(build: dict[str, Any], key: str, kind: type) -> Any:
    """``key`` of the build: at the top level as the chat sends it, or in the first variant as it is stored."""
    for place in (build, *(build.get("variants") or [])[:1]):
        if isinstance(place, dict) and isinstance(place.get(key), kind):
            return place[key]
    return kind()


def _numbers(stats: dict[str, Any], section: str) -> dict[str, float]:
    values = stats.get(section)
    if not isinstance(values, dict):
        return {}
    return {key: v for key, v in values.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _immune_to_chaos(build: dict[str, Any]) -> bool:
    """Chaos Inoculation: a warning about chaos resistance would make the AI recommend useless gear."""
    keystones = _part(build, "passives", dict).get("keystones") or []
    names = (ks.get("name") if isinstance(ks, dict) else ks for ks in keystones)
    return any(str(name or "").strip().lower() == "chaos inoculation" for name in names)


def _ignored_resistances(build: dict[str, Any]) -> dict[str, tuple[str, bool]]:
    """Resistances an equipped item makes irrelevant for damage taken: ``{"lightning": (item name, shared)}``.

    ``shared``: the item also gives nearby enemies the character's resistance, so the build wants it low.
    """
    found: dict[str, tuple[str, bool]] = {}
    for item in _part(build, "items", list):
        if not isinstance(item, dict):
            continue
        text = "\n".join(str(m) for m in item.get("modifiers") or [])
        shared = {element.lower() for element in _ENEMY_RES_EQUAL_RE.findall(text)}
        for element in map(str.lower, _IGNORED_RES_RE.findall(text)):
            found[element] = (str(item.get("name") or "an equipped item"), element in shared)
    return found


def _resistance_warnings(build: dict[str, Any], res: dict[str, float]) -> Iterator[Warning]:
    ignored = _ignored_resistances(build)
    for element in _ELEMENTS:
        if element not in res:
            continue
        value, overcap = res[element], res.get(f"{element}_overcap", 0)
        label = element.title()
        if element in ignored:
            item, shared = ignored[element]
            reason = (
                "enemies in your Presence get the same resistance, so a lower value means more damage"
                if shared
                else "do not spend gear on raising it"
            )
            yield _warning(
                "info",
                f"{label} Resistance {value:g}% is not a problem: {item} makes it irrelevant for "
                f"{label} damage taken; {reason}. Capping it only matters if that item is replaced.",
            )
        elif value < ELEMENTAL_RES_CAP:
            yield _warning(
                "critical",
                f"{label} Resistance uncapped: {value:g}% (needs +{ELEMENTAL_RES_CAP - value:g}% to reach {ELEMENTAL_RES_CAP}%).",
            )
        elif overcap < ELEMENTAL_OVERCAP_TARGET:
            yield _warning(
                "warning",
                f"{label} Resistance low overcap: {value:g}% (+{overcap:g}% overcap; <+{ELEMENTAL_OVERCAP_TARGET}%).",
            )
    if res.get("chaos", 0) < 0 and "chaos" not in ignored and not _immune_to_chaos(build):
        yield _warning("warning", f"Chaos Resistance negative: {res['chaos']:g}%.")


def _guide_warnings(view: dict[str, Any]) -> Iterator[Warning]:
    """What the build lacks at this stage of the guide. Parts for a later level are left out."""
    for slot, info in (view.get("slots") or {}).items():
        if info.get("from_level"):
            continue
        if info.get("unique") and not info.get("wearing_unique"):
            yield _warning("warning", f"Missing guide unique on {slot}: {info['unique']}.")
        unmet = [want["text"] for want in info.get("wants") or [] if want.get("have") == "no"]
        if unmet:
            more = f" (+{len(unmet) - MAX_LISTED_STATS} more)" if len(unmet) > MAX_LISTED_STATS else ""
            yield _warning("info", f"{slot} missing guide stats: {'; '.join(unmet[:MAX_LISTED_STATS])}{more}.")
    for skill in view.get("skills") or []:
        if skill.get("from_level"):
            continue
        if skill.get("have") == "no":
            yield _warning("warning", f"Missing guide active skill: {skill.get('name')}.")
            continue
        for support in skill.get("supports") or []:
            if support.get("have") == "no":
                yield _warning("warning", f"{skill.get('name')} missing guide support: {support.get('name')}.")
            elif support.get("have") == "partly":
                yield _warning("info", f"{skill.get('name')} uses different gem tier than guide: {support.get('name')}.")


def _guide_facts(view: dict[str, Any]) -> dict[str, Any]:
    stages, stage = view.get("stages") or [], int(view.get("stage") or 0)
    return {
        "name": view.get("name") or "",
        "stage_name": str(stages[stage]) if 0 <= stage < len(stages) else "",
        "uniques_worn": [
            f"{info['unique']} ({slot})"
            for slot, info in (view.get("slots") or {}).items()
            if info.get("unique") and info.get("wearing_unique") and not info.get("from_level")
        ],
    }


def evaluate_build_guardrails(
    loaded_build: dict[str, Any] | None,
    guide: dict[str, Any] | None = None,
    variant: int = 0,
) -> dict[str, Any]:
    """``{"has_checks", "warnings": [{"severity", "message"}], "guide"}``, the worst warnings first."""
    build = loaded_build if isinstance(loaded_build, dict) else {}
    stats = _part(build, "pob_stats", dict)
    resistances, defences = _numbers(stats, "resistances"), _numbers(stats, "defence")
    view = guide_view(guide, loaded_build, variant) if guide else None

    warnings = list(_resistance_warnings(build, resistances))
    warnings += [
        _warning("critical", f"Negative unreserved {label}: {defences[key]:g} (over-reserved).")
        for key, label in _RESOURCES.items()
        if defences.get(key, 0) < 0
    ]
    if view:
        warnings += _guide_warnings(view)
    return {
        "has_checks": bool(view) or not {*_ELEMENTS, "chaos"}.isdisjoint(resistances) or not _RESOURCES.keys().isdisjoint(defences),
        "warnings": sorted(warnings, key=lambda w: _SEVERITIES.index(w["severity"])),
        "guide": _guide_facts(view) if view else None,
    }


def format_guardrails_for_prompt(report: dict[str, Any]) -> str:
    """The report as a short block for the build context, or "" when there was nothing to check."""
    if not report["has_checks"]:
        return ""
    guide = report["guide"] or {}
    header = "### Build Guardrails & Guide Drift"
    if guide.get("name"):
        header += f" ({guide['name']}{' — ' + guide['stage_name'] if guide['stage_name'] else ''})"
    warnings = report["warnings"]
    lines = [header, *(f"- [{w['severity'].upper()}] {w['message']}" for w in warnings[:MAX_LISTED_WARNINGS])]
    if not warnings:
        lines.append("- All checked resistances, resources, and guide targets are aligned.")
    elif len(warnings) > MAX_LISTED_WARNINGS:
        lines.append(f"- (+{len(warnings) - MAX_LISTED_WARNINGS} more guardrail notices)")
    if guide.get("uniques_worn"):
        kept = ", ".join(guide["uniques_worn"])
        lines.append(f"- Core guide uniques equipped (do not replace without checking dependencies): {kept}")
    return "\n".join(lines)
