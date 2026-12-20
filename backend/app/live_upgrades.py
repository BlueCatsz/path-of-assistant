"""Evaluate real live PoE 2 trade listings through headless LuaJIT PoB2 (opt-in).

Reuses ``trade_price``'s exact opt-in switch (``TRADE_PRICE_CHECK_ENABLED`` / Settings),
shared rate-limit guard, and Cloudflare backoff. Never sends anything when live price
checking is off.

Instead of splurging a player's entire currency budget on one item, computes a smart
per-slot cap (default 40% of ``total_budget``, tunable via ``max_per_item``), scores every
fetched real listing with ``pob_engine.compare_item``, flags any resistance-cap breaks, and
returns the #1 winning item with its exact price, PoB2 delta, gain-per-currency, and direct
trade URL / whisper text.
"""

from __future__ import annotations

import functools
import json
import math
from typing import Any
from urllib.parse import quote

import httpx

from app.item_upgrades import RESIST_CAP, find_upgrades, score
from app.pob_engine import pob_engine
from app.tools import trade_price
from app.tools.trade import HEADERS, TRADE_SEARCH_URL, build_trade_query, load_trade_data

DEFAULT_PER_SLOT_SHARE = 0.40
DEFAULT_MAX_CANDIDATES = 8
MAX_ALLOWED_CANDIDATES = 10

_RARITY_LABELS = {
    0: "NORMAL",
    1: "MAGIC",
    2: "RARE",
    3: "UNIQUE",
}


def listing_to_item_text(entry: dict[str, Any]) -> str:
    """Convert one trade2 ``/fetch`` result entry into canonical PoE 2 clipboard item text."""
    item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
    frame = item.get("frameType", 2)
    rarity = _RARITY_LABELS.get(frame, "RARE")
    name = str(item.get("name") or "").strip()
    base_type = str(item.get("baseType") or item.get("typeLine") or "").strip()

    lines: list[str] = [f"Rarity: {rarity}"]
    if name:
        lines.append(name)
    if base_type and base_type != name:
        lines.append(base_type)

    props = item.get("properties") if isinstance(item.get("properties"), list) else []
    prop_lines: list[str] = []
    for prop in props:
        if not isinstance(prop, dict):
            continue
        pname = str(prop.get("name") or "").strip()
        vals = prop.get("values") if isinstance(prop.get("values"), list) else []
        if not pname:
            continue
        if vals and isinstance(vals[0], list) and vals[0]:
            rendered = ", ".join(str(v[0]) for v in vals if isinstance(v, list) and v)
            prop_lines.append(f"{pname}: {rendered}")
        else:
            prop_lines.append(pname)
    if prop_lines:
        lines.append("--------")
        lines.extend(prop_lines)

    if item.get("ilvl"):
        lines.append("--------")
        lines.append(f"Item Level: {item['ilvl']}")

    for mod_key in ("implicitMods", "enchantMods", "runeMods", "explicitMods", "desecratedMods", "fracturedMods"):
        mods = item.get(mod_key)
        if isinstance(mods, list) and mods:
            lines.append("--------")
            for mod in mods:
                text = str(mod).strip()
                if text:
                    suffix = " (implicit)" if mod_key == "implicitMods" else " (rune)" if mod_key == "runeMods" else ""
                    lines.append(f"{text}{suffix}")

    if item.get("corrupted"):
        lines.append("--------")
        lines.append("Corrupted")
    return "\n".join(lines)


def _extract_price(entry: dict[str, Any]) -> tuple[float | None, str]:
    listing = entry.get("listing") if isinstance(entry.get("listing"), dict) else {}
    price = listing.get("price") if isinstance(listing.get("price"), dict) else {}
    amt = price.get("amount")
    cur = str(price.get("currency") or "").strip().lower()
    try:
        return (float(amt), cur) if amt is not None else (None, cur)
    except (TypeError, ValueError):
        return None, cur


def _direct_item_url(league: str, entry: dict[str, Any], category: str | None) -> str:
    """Build a direct trade2 search pinned to the winning listing's exact seller + price + name."""
    item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
    listing = entry.get("listing") if isinstance(entry.get("listing"), dict) else {}
    account = (listing.get("account") or {}).get("name") or ""
    amount, currency = _extract_price(entry)
    query: dict[str, Any] = {"status": {"option": "any"}, "filters": {}}
    if item.get("name"):
        query["name"] = str(item["name"])
    if item.get("typeLine") and not item.get("name"):
        query["type"] = str(item["typeLine"])
    if category:
        query["filters"]["type_filters"] = {"filters": {"category": {"option": category}}}
    trade_filters: dict[str, Any] = {}
    if account:
        trade_filters["account"] = {"input": account}
    if amount is not None and currency:
        trade_filters["price"] = {"min": amount, "max": amount, "option": currency}
    if trade_filters:
        query["filters"]["trade_filters"] = {"filters": trade_filters}
    if not query["filters"]:
        del query["filters"]
    payload = {"query": query, "sort": {"price": "asc"}}
    return TRADE_SEARCH_URL.format(league=quote(league, safe="")) + "?q=" + quote(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    )


def _extract_res_cap_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    breaks: list[str] = []
    for key, label in (("FireResist", "Fire"), ("ColdResist", "Cold"), ("LightningResist", "Lightning")):
        b_val = round(float(before.get(key) or 0))
        a_val = round(float(after.get(key) or 0))
        if a_val < RESIST_CAP and a_val < b_val:
            breaks.append(f"{label} Res drops below cap: {b_val}% -> {a_val}%")
    return breaks


async def find_best_live_upgrades(
    build_xml: str,
    *,
    total_budget: float,
    currency: str = "divine",
    slot: str | None = None,
    max_per_item: float | None = None,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    league: str | None = None,
) -> dict[str, Any]:
    """Fetch real weighted trade2 listings and rank them in real headless PoB2 by gain per currency."""
    if not trade_price.price_check_enabled():
        return {
            "error": "price_check_disabled",
            "message": trade_price.DISABLED_MESSAGE,
        }
    if total_budget <= 0:
        return {"error": "invalid_budget", "message": "Provide a positive total_budget (e.g. 22)."}

    per_slot_cap = (
        round(float(max_per_item), 2)
        if max_per_item is not None and max_per_item > 0
        else round(float(total_budget) * DEFAULT_PER_SLOT_SHARE, 2)
    )
    budget_currency = (currency or "divine").strip().lower()
    cand_limit = max(1, min(int(max_candidates or DEFAULT_MAX_CANDIDATES), MAX_ALLOWED_CANDIDATES))

    audit = pob_engine.audit_items(build_xml)
    if not audit:
        return {"error": "pob_audit_failed", "message": "PoB2 could not audit the items of this build."}
    base = audit.get("base") or {}
    dps_stat = str(audit.get("dps_stat") or "CombinedDPS")

    found = find_upgrades(audit, functools.partial(pob_engine.try_mods, build_xml), slot)
    if not found:
        return {"error": "no_upgrades_found", "message": "PoB2 found no worthwhile upgrade targets for that slot."}

    target = found[0]
    spec = dict(target["weighted_trade_spec"])
    spec["max_price"] = per_slot_cap
    spec["price_currency"] = budget_currency
    if league:
        spec["league"] = league

    data = await load_trade_data()
    link = build_trade_query(spec, data)
    if link.get("unresolved"):
        # Fall back to a looser category/price query rather than dropping critical constraints silently.
        return {
            "error": "unresolved_trade_filters",
            "slot": target["slot"],
            "unresolved": link["unresolved"],
            "weighted_trade_url": link.get("url"),
            "message": "Could not map every weighted filter to official trade2 stat IDs; use the search link manually.",
        }

    guard = trade_price.RateGuard(trade_price.STATE_PATH)
    with guard.locked():
        guard.load()
        wait = max(guard.wait_needed("search", 1), guard.wait_needed("fetch", 1))
        if wait > 0:
            return {
                "error": "rate_limited",
                "retry_after_seconds": math.ceil(wait),
                "weighted_trade_url": link.get("url"),
                "message": f"Rate limit guard paused live lookup; try again in {trade_price.format_wait(wait)}.",
            }
        async with httpx.AsyncClient(headers=HEADERS, timeout=trade_price.REQUEST_TIMEOUT_SECONDS) as client:
            guard.record_check()
            s_url = trade_price.SEARCH_URL.format(league=quote(link["league"]))
            srch, err = await trade_price._request(guard, "search", lambda: client.post(s_url, json=link["query"]), link)
            if err:
                return {**err, "weighted_trade_url": link.get("url")}
            ids = [i for i in (srch.get("result") or []) if isinstance(i, str)][:cand_limit]
            if not ids:
                return {
                    "slot": target["slot"],
                    "current": target["current"],
                    "budget_plan": {
                        "total_budget": total_budget,
                        "per_slot_cap": per_slot_cap,
                        "currency": budget_currency,
                    },
                    "weighted_trade_url": link.get("url"),
                    "winner": None,
                    "runner_ups": [],
                    "message": f"No live listings matched within {per_slot_cap:g} {budget_currency}. Try raising max_per_item or checking the weighted link.",
                    "disclosure": trade_price.DISCLOSURE,
                }
            f_url = trade_price.FETCH_URL.format(ids=",".join(ids), query_id=quote(str(srch.get("id", ""))))
            got, err = await trade_price._request(guard, "fetch", lambda: client.get(f_url), link)
            if err:
                return {**err, "weighted_trade_url": link.get("url")}
            listings = [x for x in (got.get("result") or []) if isinstance(x, dict)]

    category_opt = (
        ((link.get("query") or {}).get("query") or {})
        .get("filters", {})
        .get("type_filters", {})
        .get("filters", {})
        .get("category", {})
        .get("option")
    )
    evaluated: list[dict[str, Any]] = []
    for entry in listings:
        item_text = listing_to_item_text(entry)
        cmp = pob_engine.compare_item(build_xml, item_text)
        if not cmp:
            continue
        slots_out = cmp.get("slots") or []
        matching = next(
            (s for s in slots_out if s.get("slot") == target["pob_slot"]),
            slots_out[0] if slots_out else None,
        )
        if not matching or not isinstance(matching.get("after"), dict):
            continue
        before_stats = matching.get("before") or base
        after_stats = matching["after"]
        gain = score(before_stats, after_stats, dps_stat)
        price_amt, price_cur = _extract_price(entry)
        same_cur = price_cur == budget_currency and price_amt is not None and price_amt > 0
        gain_per_unit = round(gain / price_amt, 2) if same_cur else None
        res_breaks = _extract_res_cap_breaks(before_stats, after_stats)
        item_obj = entry.get("item") if isinstance(entry.get("item"), dict) else {}
        listing_obj = entry.get("listing") if isinstance(entry.get("listing"), dict) else {}
        evaluated.append(
            {
                "name": " ".join(p for p in (item_obj.get("name"), item_obj.get("typeLine")) if p).strip(),
                "price_amount": price_amt,
                "price_currency": price_cur,
                "gain": round(gain, 1),
                "gain_per_unit": gain_per_unit,
                "dps_before": round(float(before_stats.get(dps_stat) or 0)),
                "dps_after": round(float(after_stats.get(dps_stat) or 0)),
                "ehp_before": round(float(before_stats.get("TotalEHP") or 0)),
                "ehp_after": round(float(after_stats.get("TotalEHP") or 0)),
                "res_cap_breaks": res_breaks,
                "direct_trade_url": _direct_item_url(link["league"], entry, category_opt),
                "seller": (listing_obj.get("account") or {}).get("name") or "",
                "whisper": str(listing_obj.get("whisper") or ""),
            }
        )

    # Prefer items that keep all elemental resistances capped AND maximize PoB2 gain per currency unit
    evaluated.sort(
        key=lambda r: (
            len(r["res_cap_breaks"]) > 0,
            -(r["gain_per_unit"] if r["gain_per_unit"] is not None else -1e9),
            -r["gain"],
        )
    )
    winner = evaluated[0] if evaluated else None
    return {
        "slot": target["slot"],
        "current": target["current"],
        "budget_plan": {
            "total_budget": total_budget,
            "per_slot_cap": per_slot_cap,
            "currency": budget_currency,
            "note": (
                f"Capped at {per_slot_cap:g} {budget_currency} per slot "
                f"(~{int(DEFAULT_PER_SLOT_SHARE * 100)}% of {total_budget:g} {budget_currency}) "
                "so you can upgrade 2-3 slots instead of spending everything on one item."
            ),
        },
        "weighted_trade_url": link.get("url"),
        "evaluated_count": len(evaluated),
        "winner": winner,
        "runner_ups": evaluated[1:4],
        "disclosure": trade_price.DISCLOSURE,
    }
