"""One listing of the trade site: its text for PoB2, its price, a link to it, and what PoB2 says about it."""

from __future__ import annotations

import copy
import math
import re
from typing import Any

from app.exchange_rates import exchange_rates
from app.item_upgrades import MIN_GAIN, RESIST_CAP, res_ignored, score
from app.pob_trade_query import ELEMENTAL_RESISTANCES, NUMBER_RE
from app.tools.trade import encode_pob_trade_url

# The trade site marks up game terms: "[Resistances|Fire Resistance]", "[Armour]"
_MARKUP_RE = re.compile(r"\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]")
# Groups of mods in the site's answer -> the suffix PoB2 reads in an item text
_MOD_GROUPS = {
    "implicitMods": " (implicit)",
    "enchantMods": "",
    "runeMods": " (rune)",
    "explicitMods": "",
    "desecratedMods": "",
    "fracturedMods": "",
}
_RARITIES = {0: "NORMAL", 1: "MAGIC", 2: "RARE", 3: "UNIQUE"}
_SECTION = "--------"
_SHOWN_MODS = 8
# Listings this close to the biggest gain count as equally good: the cheaper one wins
NEAR_BEST_SHARE = 0.9
# An upgrade below this gain that costs over half of the slot's budget is called overpriced
_MARGINAL_PERCENT = 3.0
_MARGINAL_PRICE_SHARE = 0.5


def _part(source: Any, key: str) -> dict[str, Any]:
    value = source.get(key) if isinstance(source, dict) else None
    return value if isinstance(value, dict) else {}


def _plain_text(value: Any) -> str:
    """Trade-site text without its markup: ``+30% to [Resistances|Fire Resistance]`` -> ``+30% to Fire Resistance``."""
    return _MARKUP_RE.sub(r"\1", str(value or "")).strip()


def _mod_text(mod: Any) -> str:
    """The line(s) of one listing mod: ``{"description": ...}`` today, a bare string in older responses."""
    return _plain_text(mod.get("description") if isinstance(mod, dict) else mod)


def _property_line(prop: dict[str, Any]) -> str:
    name = _plain_text(prop.get("name"))
    values = ", ".join(_plain_text(v[0]) for v in prop.get("values") or [] if isinstance(v, list) and v)
    return f"{name}: {values}" if name and values else name


def listing_to_item_text(entry: dict[str, Any]) -> str:
    """Convert one trade2 ``/fetch`` result entry into canonical PoE 2 clipboard item text."""
    item = _part(entry, "item")
    rarity = str(item.get("rarity") or "").upper() or _RARITIES.get(item.get("frameType", 2), "RARE")
    name = str(item.get("name") or "").strip()
    base_type = str(item.get("baseType") or item.get("typeLine") or "").strip()
    properties = [_property_line(p) for p in item.get("properties") or [] if isinstance(p, dict)]
    sections = [
        [f"Rarity: {rarity}", name, base_type if base_type != name else ""],
        properties,
        [f"Item Level: {item['ilvl']}"] if item.get("ilvl") else [],
        *(
            [f"{line}{suffix}" for mod in item.get(group) or [] for line in _mod_text(mod).splitlines()]
            for group, suffix in _MOD_GROUPS.items()
        ),
        ["Corrupted"] if item.get("corrupted") else [],
    ]
    texts = ["\n".join(line for line in section if line) for section in sections]
    return f"\n{_SECTION}\n".join(text for text in texts if text)


def listing_price(entry: dict[str, Any]) -> tuple[float | None, str]:
    """(amount, currency) the seller asks; the amount is None when there is no price."""
    price = _part(_part(entry, "listing"), "price")
    currency = str(price.get("currency") or "").strip().lower()
    try:
        return float(price["amount"]), currency
    except (KeyError, TypeError, ValueError):
        return None, currency


def _listing_mods(item: dict[str, Any]) -> list[str]:
    texts = [_mod_text(mod) for group in _MOD_GROUPS if group != "runeMods" for mod in item.get(group) or []]
    return [text for text in texts if text][:_SHOWN_MODS]


def _exact_mod_filters(item: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    """Stat filters that only this item's rolls match, from the stat ids the listing carries."""
    values: dict[str, list[float]] = {}
    for mod in item.get("explicitMods") or []:
        stat_id = str(mod.get("hash") or "") if isinstance(mod, dict) else ""
        if stat_id.startswith("stat.explicit."):
            text = _mod_text(mod)
            numbers = [float(n) for n in NUMBER_RE.findall(text)]
            # "Adds 3 to 7" is searched by its average and "reduced" by a negative value: leave those out
            usable = len(numbers) == 1 and not re.search(r"\b(reduced|less)\b", text)
            values.setdefault(stat_id.removeprefix("stat."), []).extend(numbers if usable else [0.0, 0.0])
    # A stat the item has twice is searched by its total, which the text does not show
    exact = [(sid, nums[0]) for sid, nums in values.items() if len(nums) == 1]
    return [{"id": sid, "value": {"min": n, "max": n}} for sid, n in exact[:limit]]


def direct_item_url(league: str, entry: dict[str, Any], query: dict[str, Any]) -> str:
    """A trade2 link to this one item: exact seller, exact price, base type and a few exact rolls.

    The rolls tell it apart from the seller's other items at that price. Without a weighted sum the
    search also opens for a player who is not logged in on the trade site. ``query`` is the search
    that found the item; its other filters stay.
    """
    item = _part(entry, "item")
    exact = copy.deepcopy(query)
    rolls = _exact_mod_filters(item)
    exact["stats"] = [{"type": "and", "filters": rolls}] if rolls else []
    if item.get("baseType"):
        exact["type"] = str(item["baseType"])
    filters = exact.setdefault("filters", {}).setdefault("trade_filters", {}).setdefault("filters", {})
    seller = _seller(entry)
    if seller:
        filters["account"] = {"input": seller}
    amount, currency = listing_price(entry)
    if amount is not None and currency:
        filters["price"] = {"min": amount, "max": amount, "option": currency}
    return encode_pob_trade_url(league, exact)


def _seller(entry: dict[str, Any]) -> str:
    return str(_part(_part(entry, "listing"), "account").get("name") or "").strip()


def _resistance_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    breaks = []
    for key, label in ELEMENTAL_RESISTANCES:
        now, then = round(float(before.get(key) or 0)), round(float(after.get(key) or 0))
        if then < RESIST_CAP and then < now and not res_ignored(after, key):
            breaks.append(f"{label} Res drops below cap: {now}% -> {then}%")
    return breaks


def _spirit_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    now, then = before.get("SpiritUnreserved"), after.get("SpiritUnreserved")
    if isinstance(now, (int, float)) and isinstance(then, (int, float)) and then < min(0.0, now):
        return [f"Spirit drops further: {round(now)} -> {round(then)} unreserved"]
    return []


def attribute_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Attribute requirements the swap leaves unmet; a shortage the build already has only counts when it grows."""
    breaks = []
    for key in ("Str", "Dex", "Int"):
        have, need = after.get(key), after.get(f"Req{key}")
        if not isinstance(have, (int, float)) or not isinstance(need, (int, float)):
            continue
        short_before = max(0.0, float(before.get(f"Req{key}") or 0) - float(before.get(key) or 0))
        if need - have > short_before:
            breaks.append(f"Short on {key}: {round(have)} / {round(need)} required")
    return breaks


def _percent(before: float, after: float) -> float:
    return round((after / before - 1) * 100, 1) if before > 0 else 0.0


def _rounded(value: Any) -> int | None:
    return round(float(value)) if isinstance(value, (int, float)) else None


def judge_listing(
    entry: dict[str, Any],
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    dps_stat: str,
    budget_currency: str,
    budget: float,
    rates_fit: bool,
) -> dict[str, Any]:
    """What PoB2's numbers with (``after``) and without the item mean for the player, for its price.

    ``rates_fit``: the exchange rates are the league's own; else only prices in ``budget_currency`` compare.
    """
    item = _part(entry, "item")
    amount, currency = listing_price(entry)
    # Sellers price in whatever they like: the gain per orb needs one currency
    comparable = rates_fit or currency == budget_currency
    price = exchange_rates.convert(amount, currency, budget_currency) if comparable else None
    gain = score(before, after, dps_stat)
    dps, ehp = ([float(stats.get(key) or 0) for stats in (before, after)] for key in (dps_stat, "TotalEHP"))
    dps_pct, ehp_pct = _percent(*dps), _percent(*ehp)
    spirit_free = [stats.get("SpiritUnreserved") for stats in (before, after)]
    breaks = {
        "res_cap_breaks": _resistance_breaks(before, after),
        "spirit_breaks": _spirit_breaks(before, after),
        "attr_breaks": attribute_breaks(before, after),
    }
    warning = None
    if price and price > budget * _MARGINAL_PRICE_SHARE and max(dps_pct, ehp_pct) < _MARGINAL_PERCENT:
        warning = (
            f"Marginal upgrade ({dps_pct:+.1f}% DPS / {ehp_pct:+.1f}% EHP) "
            f"for {amount:g} {currency} — likely overpriced for this slot."
        )
    elif 0 < gain < MIN_GAIN:
        warning = f"Small upgrade only ({dps_pct:+.1f}% DPS / {ehp_pct:+.1f}% EHP)."
    return {
        "name": " ".join(p for p in (item.get("name"), item.get("typeLine")) if p).strip(),
        "price_amount": amount,
        "price_currency": currency,
        "price_in_budget_currency": round(price, 2) if price and currency != budget_currency else None,
        "gain": round(gain, 1),
        "gain_per_unit": round(gain / price, 2) if price else None,
        "dps_before": round(dps[0]),
        "dps_after": round(dps[1]),
        "dps_pct": dps_pct,
        "ehp_before": round(ehp[0]),
        "ehp_after": round(ehp[1]),
        "ehp_pct": ehp_pct,
        "spirit_before": round(float(before.get("Spirit") or 0)),
        "spirit_after": round(float(after.get("Spirit") or 0)),
        "spirit_unreserved_before": _rounded(spirit_free[0]),
        "spirit_unreserved_after": _rounded(spirit_free[1]),
        **breaks,
        "has_break": any(breaks.values()),
        "helps_spirit_deficit": all(isinstance(v, (int, float)) for v in spirit_free) and spirit_free[0] < min(0, spirit_free[1]),
        "marginal_warning": warning,
        "mods": _listing_mods(item),
        "seller": _seller(entry),
        "whisper": str(_part(entry, "listing").get("whisper") or ""),
    }


def rank_listings(judged: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(winner, up to 3 runner-ups) of the listings PoB2 calls an upgrade.

    The biggest gain wins, not the best gain per currency: that is always some nearly free item that
    changes nothing. Of listings about as good as the biggest one the cheapest wins. The best value
    comes right behind it (``best_value``). An item that breaks a cap or requirement never wins; it is
    listed last, with its ``*_breaks``.
    """
    upgrades = [r for r in judged if r["gain"] > 0]
    clean = [r for r in upgrades if not r["has_break"]]
    worthwhile = [r for r in clean if not r["marginal_warning"]] or clean

    def price(row: dict[str, Any]) -> float:
        amount = row["price_amount"] if row["price_in_budget_currency"] is None else row["price_in_budget_currency"]
        # No exchange rate: the price cannot be compared
        return math.inf if row["gain_per_unit"] is None or amount is None else float(amount)

    winner: dict[str, Any] | None = None
    ranked: list[dict[str, Any]] = []
    if worthwhile:
        enough = max(r["gain"] for r in worthwhile) * NEAR_BEST_SHARE
        winner = min(
            (r for r in worthwhile if r["gain"] >= enough),
            key=lambda r: (not r["helps_spirit_deficit"], price(r), -r["gain"]),
        )
        value = max(worthwhile, key=lambda r: -math.inf if r["gain_per_unit"] is None else r["gain_per_unit"])
        if value is not winner and value["gain_per_unit"] is not None:
            value["best_value"] = True
            ranked.append(value)
    rest = [r for r in upgrades if r is not winner and not any(r is x for x in ranked)]
    rest.sort(key=lambda r: (r["has_break"], bool(r["marginal_warning"]), -r["gain"], price(r)))
    return winner, (ranked + rest)[:3]
