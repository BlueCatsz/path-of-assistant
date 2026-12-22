"""Deterministic build-health & guide-drift guardrails for Path of Exile 2 builds.

Computes unambiguous checks in Python (never LLM guesswork) from the authoritative PoB2
stats stored on ``loaded_build`` and, when attached, the active stage returned by
``app.build_guide.guide_view``. The compact Markdown output is injected into the
protected section of the build context so the AI stays aligned with the chosen build.

Note: PoE 2's Build Planner ``.build`` JSON schema parsed by ``app.build_guide`` carries
gear slots and skills (no passive node IDs), so passive-tree drift is intentionally not
fabricated here.
"""

from __future__ import annotations

import re
from typing import Any

from app.build_guide import guide_view

ELEMENTAL_RES_CAP = 75
ELEMENTAL_OVERCAP_TARGET = 15
CHAOS_RES_WARN_BELOW = 0

# "Lightning Resistance does not affect Lightning damage taken" (Doryani's Prototype)
_IGNORED_RES_RE = re.compile(r"\b(fire|cold|lightning|chaos) resistance does not affect \1 damage taken", re.I)
_ENEMY_RES_EQUAL_RE = re.compile(r"\benemies in your presence have (\w+) resistance equal to yours", re.I)

_SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


def _add_warning(
    warnings: list[dict[str, str]],
    severity: str,
    category: str,
    message: str,
) -> None:
    warnings.append({"severity": severity, "category": category, "message": message})


def _extract_pob_stats(loaded_build: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(loaded_build, dict):
        return {}
    if isinstance(loaded_build.get("pob_stats"), dict):
        return loaded_build["pob_stats"]
    variants = loaded_build.get("variants") or []
    if variants and isinstance(variants[0], dict) and isinstance(variants[0].get("pob_stats"), dict):
        return variants[0]["pob_stats"]
    return {}


def _allocated_keystones(loaded_build: dict[str, Any] | None) -> set[str]:
    """Lower-cased keystone names on the build's tree (flattened or ``variants[0]`` layout)."""
    if not isinstance(loaded_build, dict):
        return set()
    passives = loaded_build.get("passives")
    if not isinstance(passives, dict):
        variants = loaded_build.get("variants") or []
        first = variants[0] if variants and isinstance(variants[0], dict) else {}
        passives = first.get("passives") if isinstance(first.get("passives"), dict) else {}
    names: set[str] = set()
    for ks in passives.get("keystones") or []:
        name = ks.get("name") if isinstance(ks, dict) else ks
        if name:
            names.add(str(name).strip().lower())
    return names


def _ignored_resistances(loaded_build: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Resistances an equipped item makes irrelevant for damage taken: ``{"lightning": {"item", "shared"}}``.

    ``shared`` is set when the item also gives nearby enemies the character's resistance, so a
    negative value is what the build wants.
    """
    if not isinstance(loaded_build, dict):
        return {}
    items = loaded_build.get("items")
    if not isinstance(items, list):
        variants = loaded_build.get("variants") or []
        first = variants[0] if variants and isinstance(variants[0], dict) else {}
        items = first.get("items") if isinstance(first.get("items"), list) else []
    found: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        text = "\n".join(str(m) for m in item.get("modifiers") or [])
        shared = {m.lower() for m in _ENEMY_RES_EQUAL_RE.findall(text)}
        for element in _IGNORED_RES_RE.findall(text):
            key = element.lower()
            found[key] = {"item": str(item.get("name") or "an equipped item"), "shared": key in shared}
    return found


def _check_resistances(
    pob_stats: dict[str, Any],
    warnings: list[dict[str, str]],
    *,
    chaos_immune: bool = False,
    ignored: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ignored = ignored or {}
    res = pob_stats.get("resistances") if isinstance(pob_stats.get("resistances"), dict) else {}
    checked: dict[str, Any] = {}
    for key, label in (("fire", "Fire"), ("cold", "Cold"), ("lightning", "Lightning")):
        val = res.get(key)
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            continue
        overcap = res.get(f"{key}_overcap")
        oc_val = overcap if isinstance(overcap, (int, float)) and not isinstance(overcap, bool) else 0
        checked[key] = {"value": val, "overcap": oc_val, "cap": ELEMENTAL_RES_CAP}
        if key in ignored:
            checked[key]["ignored"] = True
            why = ignored[key]
            reason = (
                "enemies in your Presence get the same resistance, so a lower value means more damage"
                if why["shared"]
                else "do not spend gear on raising it"
            )
            _add_warning(
                warnings,
                "info",
                "resistances",
                f"{label} Resistance {val:g}% is not a problem: {why['item']} makes it irrelevant for "
                f"{label} damage taken; {reason}. Capping it only matters if that item is replaced.",
            )
        elif val < ELEMENTAL_RES_CAP:
            deficit = ELEMENTAL_RES_CAP - val
            _add_warning(
                warnings,
                "critical",
                "resistances",
                f"{label} Resistance uncapped: {val:g}% (needs +{deficit:g}% to reach {ELEMENTAL_RES_CAP}%).",
            )
        elif oc_val < ELEMENTAL_OVERCAP_TARGET:
            _add_warning(
                warnings,
                "warning",
                "resistances",
                f"{label} Resistance low overcap: {val:g}% (+{oc_val:g}% overcap; <+{ELEMENTAL_OVERCAP_TARGET}%).",
            )

    chaos = res.get("chaos")
    if isinstance(chaos, (int, float)) and not isinstance(chaos, bool):
        checked["chaos"] = {"value": chaos, "warn_below": CHAOS_RES_WARN_BELOW}
        if chaos_immune or "chaos" in ignored:
            # Chaos Inoculation makes the character immune to chaos damage: chaos res is irrelevant,
            # and telling the AI it is a problem pushes it to recommend useless gear swaps.
            checked["chaos"]["immune"] = True
        elif chaos < CHAOS_RES_WARN_BELOW:
            _add_warning(
                warnings,
                "warning",
                "resistances",
                f"Chaos Resistance negative: {chaos:g}%.",
            )
    return checked


def _check_resources(pob_stats: dict[str, Any], warnings: list[dict[str, str]]) -> dict[str, Any]:
    defn = pob_stats.get("defence") if isinstance(pob_stats.get("defence"), dict) else {}
    checked: dict[str, Any] = {}
    for key, label in (("spirit_unreserved", "Spirit"), ("mana_unreserved", "Mana"), ("life_unreserved", "Life")):
        val = defn.get(key)
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            continue
        checked[key] = val
        if val < 0:
            _add_warning(
                warnings,
                "critical",
                "resources",
                f"Negative unreserved {label}: {val:g} (over-reserved).",
            )
    return checked


def _check_guide(
    guide: dict[str, Any],
    loaded_build: dict[str, Any] | None,
    variant: int,
    warnings: list[dict[str, str]],
) -> dict[str, Any]:
    view = guide_view(guide, loaded_build, variant)
    stage_idx = int(view.get("stage") or 0)
    stages = view.get("stages") or []
    stage_name = str(stages[stage_idx]) if 0 <= stage_idx < len(stages) else ""

    missing_uniques: list[dict[str, Any]] = []
    equipped_uniques: list[dict[str, str]] = []
    slot_gaps: list[dict[str, Any]] = []

    for slot, info in (view.get("slots") or {}).items():
        unique_name = str(info.get("unique") or "").strip()
        from_level = info.get("from_level")
        if unique_name and not from_level:
            if info.get("wearing_unique"):
                equipped_uniques.append({"slot": slot, "name": unique_name})
            else:
                missing_uniques.append({"slot": slot, "name": unique_name})
                _add_warning(
                    warnings,
                    "warning",
                    "uniques",
                    f"Missing guide unique on {slot}: {unique_name}.",
                )
        unmet = [w["text"] for w in (info.get("wants") or []) if w.get("have") == "no" and not from_level]
        if unmet:
            slot_gaps.append({"slot": slot, "missing": unmet})
            preview = "; ".join(unmet[:3]) + (f" (+{len(unmet) - 3} more)" if len(unmet) > 3 else "")
            _add_warning(warnings, "info", "slots", f"{slot} missing guide stats: {preview}.")

    missing_skills: list[str] = []
    missing_supports: list[dict[str, str]] = []
    tier_mismatches: list[dict[str, str]] = []
    for skill in view.get("skills") or []:
        if skill.get("from_level"):
            continue
        sname = str(skill.get("name") or "")
        if skill.get("have") == "no":
            missing_skills.append(sname)
            _add_warning(warnings, "warning", "skills", f"Missing guide active skill: {sname}.")
            continue
        for sup in skill.get("supports") or []:
            sup_name = str(sup.get("name") or "")
            if sup.get("have") == "no":
                missing_supports.append({"skill": sname, "support": sup_name})
                _add_warning(warnings, "warning", "skills", f"{sname} missing guide support: {sup_name}.")
            elif sup.get("have") == "partly":
                tier_mismatches.append({"skill": sname, "support": sup_name})
                _add_warning(warnings, "info", "skills", f"{sname} uses different gem tier than guide: {sup_name}.")

    return {
        "name": view.get("name") or "",
        "stage": stage_idx,
        "stage_name": stage_name,
        "required_uniques": {"missing": missing_uniques, "equipped": equipped_uniques},
        "skills": {
            "missing": missing_skills,
            "missing_supports": missing_supports,
            "tier_mismatches": tier_mismatches,
        },
        "slot_gaps": slot_gaps,
    }


def evaluate_build_guardrails(
    loaded_build: dict[str, Any] | None,
    guide: dict[str, Any] | None = None,
    variant: int = 0,
) -> dict[str, Any]:
    """Deterministically evaluate build health and guide drift without LLM guesswork."""
    warnings: list[dict[str, str]] = []
    pob_stats = _extract_pob_stats(loaded_build)

    chaos_immune = "chaos inoculation" in _allocated_keystones(loaded_build)
    ignored = _ignored_resistances(loaded_build)
    resistances = (
        _check_resistances(pob_stats, warnings, chaos_immune=chaos_immune, ignored=ignored) if pob_stats else {}
    )
    resources = _check_resources(pob_stats, warnings) if pob_stats else {}
    guide_report = _check_guide(guide, loaded_build, variant, warnings) if guide else None

    warnings.sort(key=lambda w: _SEVERITY_ORDER.get(w["severity"], 99))
    has_checks = bool(resistances or resources or guide_report)
    return {
        "has_checks": has_checks,
        "resistances": resistances,
        "resources": resources,
        "guide": guide_report,
        "warnings": warnings,
    }


def format_guardrails_for_prompt(report: dict[str, Any] | None) -> str:
    """Render a compact, unambiguous guardrails block for LLM context injection."""
    if not report or not report.get("has_checks"):
        return ""

    guide_info = report.get("guide")
    header = "### Build Guardrails & Guide Drift"
    if guide_info and guide_info.get("name"):
        stage_label = f" — {guide_info['stage_name']}" if guide_info.get("stage_name") else ""
        header = f"### Build Guardrails & Guide Drift ({guide_info['name']}{stage_label})"

    warnings = report.get("warnings") or []
    equipped = ((guide_info or {}).get("required_uniques") or {}).get("equipped") or []

    lines = [header]
    if not warnings:
        lines.append("- All checked resistances, resources, and guide targets are aligned.")
    else:
        for w in warnings[:16]:
            tag = w["severity"].upper()
            lines.append(f"- [{tag}] {w['message']}")
        if len(warnings) > 16:
            lines.append(f"- (+{len(warnings) - 16} more guardrail notices; check `/api/build-guide/guardrails`)")

    if equipped:
        kept = ", ".join(f"{u['name']} ({u['slot']})" for u in equipped)
        lines.append(f"- Core guide uniques equipped (do not replace without checking dependencies): {kept}")

    return "\n".join(lines)
