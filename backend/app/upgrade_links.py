"""The best item upgrades of a build, each with a trade search for the mods that make it one."""

from __future__ import annotations

import asyncio
import functools
from typing import Any

from app.item_upgrades import find_upgrades
from app.pob_engine import pob_engine
from app.tools.trade import build_trade_search_link

MAX_UPGRADES = 10


async def upgrades_with_links(
    build_xml: str,
    *,
    slot: str | None = None,
    limit: int = 3,
    max_price: float | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    """Up to ``limit`` upgrades (of paperdoll ``slot`` only when given), biggest gain first."""
    # PoB2 answers one call at a time and blocks: keep it off the event loop
    audit = await asyncio.to_thread(pob_engine.audit_items, build_xml)
    if not audit:
        return {"error": "PoB2 could not audit the items of this build."}
    found = await asyncio.to_thread(find_upgrades, audit, functools.partial(pob_engine.try_mods, build_xml), slot or None)
    upgrades = []
    for upgrade in found[: max(1, min(limit, MAX_UPGRADES))]:
        spec = dict(upgrade.pop("trade_spec"))
        if max_price is not None:
            spec |= {"max_price": max_price, "price_currency": currency or "exalted"}
        link = await build_trade_search_link(spec)
        unresolved = link.get("unresolved")
        upgrade["trade_url"] = None if unresolved else link.get("url")
        if unresolved:
            upgrade["trade_unresolved"] = unresolved
        upgrades.append(upgrade)
    return {"count": len(upgrades), "upgrades": upgrades}
