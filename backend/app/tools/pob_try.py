"""Chat tool: PoB2's before and after for items the model writes down itself.

Pasted items are already compared before the model answers. This covers the rest: the same item with
another rune, one from a screenshot, one the user describes. Nothing is changed or stored.
"""

from __future__ import annotations

from typing import Any

from app.item_compare import _paperdoll_slot_in_use, character_impact_from_pob, normalise_slot
from app.item_translate import is_english_item, translate_item_offline
from app.pob_engine import pob_engine
from app.tools.passive_respec_tool import stored_build_xml

MAX_ITEMS = 20


def _try_item(build_xml: str, raw_item: str, slot: str | None) -> dict[str, Any]:
    # A literal \n works as a line break in every shell
    text = raw_item.replace("\\r", "").replace("\\n", "\n").strip()
    if not is_english_item(text):
        offline = translate_item_offline(text)
        if not offline.get("ok"):
            return {"ok": False, "message": "The item is not in English and could not be translated: write its mods in English."}
        text = offline["text"]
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
