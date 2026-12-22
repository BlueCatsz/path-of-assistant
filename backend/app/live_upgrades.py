"""Evaluate real live PoE 2 trade listings through headless LuaJIT PoB2 (opt-in).

Reuses ``trade_price``'s exact opt-in switch (``TRADE_PRICE_CHECK_ENABLED`` / Settings),
shared rate-limit guard, and Cloudflare backoff. Never sends anything when live price
checking is off.

One lookup: PoB2 weighs the slot (``pob_trade_query``), the site is asked for listings with most of
the mods it values, and PoB2 calculates the build with each one (``live_listings``). The trade site
refuses every weighted-sum search without a login, so the player gets the weighted search as a link
and the lookup asks for "at least N of the mods PoB2 values most" instead. One slot gets a share of
the budget (default 40%), not all of it.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import math
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.exchange_rates import exchange_rates
from app.item_compare import POB_TO_PAPERDOLL_ALL_SETS
from app.item_upgrades import find_upgrades, trade_spec, wearable_mods
from app.live_listings import direct_item_url, judge_listing, listing_price, listing_to_item_text, rank_listings
from app.pob_engine import pob_engine
from app.pob_trade_query import (
    MIN_WEIGHT_RELAX,
    NUMBER_RE,
    PASTE_TIP,
    SORT_HINT,
    slot_in_active_set,
    generate_pob_trade_link,
    resolve_pob_slot,
)
from app.tools import trade_price
from app.tools.trade import HEADERS, item_class, load_trade_data, resolve_stat

# Stat filters in one live search. Measured without a login on 2026-12-22: 10 are accepted, 15 are
# "too complex", and a weighted-sum group is refused even with a single filter.
LIVE_MAX_FILTERS = 9
_LIVE_MIN_FILTERS = 3
# The rate guard's share is 2 searches per 10 seconds, so one lookup must get by with that
_LIVE_SEARCHES = 2
# Mods worth less than this share of the best one only dilute the search
_LIVE_MIN_SHARE = 0.05
# A second lookup right after the first one waits out the rate guard's short window (10 seconds)
# instead of failing; anything longer is reported to the player
_MAX_RATE_WAIT_SECONDS = 15.0

DEFAULT_PER_SLOT_SHARE = 0.40
MAX_CANDIDATES = 20


class _LookupEnded(Exception):
    """The lookup stops here with this answer for the player."""

    def __init__(self, error: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.answer = {"error": error, "message": message, **details}


@dataclass(frozen=True)
class _Budget:
    total: float
    per_slot: float
    currency: str
    own_cap: bool

    @classmethod
    def of(cls, total: Any, currency: str | None, max_per_item: Any) -> _Budget:
        amount = _positive(total)
        if amount is None:
            raise _LookupEnded("invalid_budget", "Provide a positive total_budget (e.g. 22).")
        cap = _positive(max_per_item)
        # A cap above the whole budget is meaningless: one slot never gets more than that
        per_slot = min(cap, amount) if cap else amount * DEFAULT_PER_SLOT_SHARE
        return cls(amount, round(per_slot, 2), (currency or "divine").strip().lower(), cap is not None)

    def plan(self) -> dict[str, Any]:
        note = f"Capped at {self.per_slot:g} {self.currency} per slot "
        if self.own_cap:
            note += "(your max per item)."
        else:
            note += (
                f"(~{int(DEFAULT_PER_SLOT_SHARE * 100)}% of {self.total:g} {self.currency}) "
                "so you can upgrade 2-3 slots instead of spending everything on one item."
            )
        return {"total_budget": self.total, "per_slot_cap": self.per_slot, "currency": self.currency, "note": note}


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


async def _typical_rolls(audit: dict[str, Any], pob_slot: str, category: str | None) -> dict[str, float]:
    """Trade stat id -> lowest roll of a good, findable tier of that mod on the item in ``pob_slot``."""
    entry = next((s for s in audit.get("slots") or [] if s.get("slot") == pob_slot), None)
    if not entry or not entry.get("mods"):
        return {}
    data = await load_trade_data()
    level = int(audit.get("level") or 1)
    searched_class = item_class(category, None, data.get("items") or [])
    rolls: dict[str, float] = {}
    # Pure mods first: a hybrid holds a smaller roll of the same stat
    for mod in sorted(wearable_mods(list(entry.get("mods") or []), level, 2), key=lambda m: len(m["lines"])):
        for stat in trade_spec(str(entry.get("type") or ""), [mod], level)["stats"]:
            hit = resolve_stat(stat["text"], data.get("stats") or [], item_class=searched_class)
            number = NUMBER_RE.search(stat["text"])
            if "error" in hit or not number:
                continue
            roll = float(stat.get("min") or number.group(0))
            for sid in hit.get("ids") or [hit["id"]]:
                rolls.setdefault(sid, roll)
    return rolls


def _live_mod_filters(
    query_table: dict[str, Any], rolls: dict[str, float], *, relax: float = 1.0
) -> list[dict[str, Any]]:
    """The mods a live search asks for: those of the weighted query that add most at a typical roll.

    Without any known roll (an empty slot) it asks for the mods with the biggest weights at any roll.
    """
    groups = [g for g in query_table.get("stats") or [] if isinstance(g, dict)]
    required = {f.get("id") for g in groups if g.get("type") != "weight" for f in g.get("filters") or []}
    room = max(_LIVE_MIN_FILTERS, LIVE_MAX_FILTERS - len(required))
    worth: list[tuple[float, float, str]] = []
    for group in groups:
        for f in (group.get("filters") or []) if group.get("type") == "weight" else []:
            weight = float((f.get("value") or {}).get("weight") or 0)
            if weight > 0 and f.get("id") not in required:
                worth.append((weight * rolls.get(f["id"], 0.0), weight, f["id"]))
    known = sorted((w for w in worth if w[0] > 0), key=lambda w: -w[0])
    if not known:
        return [{"id": sid} for _, _, sid in sorted(worth, key=lambda w: -w[1])[:room]]
    return [
        {"id": sid, "value": {"min": math.floor(rolls[sid] * relax * 100) / 100}}
        for value, _, sid in known[:room]
        if value >= known[0][0] * _LIVE_MIN_SHARE
    ]


def _live_search_body(
    query_table: dict[str, Any], mods: list[dict[str, Any]], need: int, order: str = "asc"
) -> dict[str, Any]:
    """The weighted query as a search the site runs without a login: at least ``need`` of ``mods``, by price."""
    query = copy.deepcopy(query_table)
    stats = [g for g in query.get("stats") or [] if g.get("type") != "weight" and g.get("filters")]
    if mods and need > 0:
        stats.insert(0, {"type": "count", "value": {"min": need}, "filters": copy.deepcopy(mods)})
    query["stats"] = stats
    return {"query": query, "sort": {"price": order}}


def _live_searches(mod_count: int) -> list[tuple[int, str]]:
    """(How many of the mods to ask for, price order) of each search, strictest first.

    The first search leaves one mod open: listings with every wanted mod are rare, and a search
    spent on finding none is half of what a lookup may send.
    """
    first = max(1, min(mod_count, 4) - 1) if mod_count else 0
    return [(need, "asc") for need in range(first, max(0, first - _LIVE_SEARCHES), -1)] or [(0, "asc")]


def _waiting_time(guard: Any, fetches: int) -> float:
    return max(guard.wait_needed("search", _LIVE_SEARCHES), guard.wait_needed("fetch", fetches))


async def _wait_for_rate_limit(guard: Any, fetches: int) -> None:
    """Sit out a short pause of the rate guard before a lookup.

    It sleeps without holding the locks and gives up on a longer pause; the lookup reports that one.
    """
    left = _MAX_RATE_WAIT_SECONDS
    while True:
        async with trade_price._lock, trade_price._process_lock(guard):
            guard.load()
            wait = _waiting_time(guard, fetches)
        if not 0 < wait <= left:
            return
        await asyncio.sleep(wait + 0.05)
        left -= wait + 0.05


def _rate_limited(wait: float, what: str) -> _LookupEnded:
    message = f"{what}; try again in {trade_price.format_wait(wait)}."
    return _LookupEnded("rate_limited", message, retry_after_seconds=math.ceil(wait))


class _SiteLookup:
    """The requests of one lookup, inside the rate guard. ``partial``: it was cut short after the first listings."""

    def __init__(self, client: httpx.AsyncClient, guard: Any, link: dict[str, Any], limit: int) -> None:
        self._client = client
        self._guard = guard
        self._link = link
        self._limit = limit
        self.search_url: str | None = None
        self.found_any = False
        self.partial = False

    async def search(self, query: dict[str, Any], mods: list[dict[str, Any]]) -> dict[str, str]:
        """Listing id -> the search it came from (a fetch must name its search). Asks for fewer mods until enough match."""
        ids: dict[str, str] = {}
        searches = _live_searches(len(mods))
        while searches and len(ids) < self._limit:
            wait = self._guard.wait_needed("search", 1) if self.search_url else 0
            if wait > 0:
                if ids:
                    self.partial = True
                    break
                # Cut short is not the same as "nothing matched"
                raise _rate_limited(
                    wait, "No listing had enough of the wanted mods, and the rate limit guard paused the wider search"
                )
            need, order = searches[0]
            found, error = await self._post_search(_live_search_body(query, mods, need, order))
            if error:
                if self._too_complex(error) and len(mods) > _LIVE_MIN_FILTERS:
                    # The site lowered its limit: ask for fewer mods
                    mods = mods[:-_LIVE_MIN_FILTERS]
                    searches = _live_searches(len(mods))
                    continue
                if ids:
                    self.partial = True
                    break
                raise _LookupEnded(**error, sort_hint=SORT_HINT, paste_tip=PASTE_TIP)
            searches = searches[1:]
            query_id = quote(str(found.get("id", "")))
            new = [i for i in found.get("result") or [] if isinstance(i, str) and i not in ids]
            if query_id and (new or not self.search_url):
                self.search_url = f"https://www.pathofexile.com/trade2/search/poe2/{quote(self._link['league'])}/{query_id}"
            room = self._limit - len(ids)
            if order == "asc" and not ids and len(new) > room > 1:
                # More matches than PoB2 will check: half bargains, half the dearest in budget
                room -= room // 2
                searches.insert(0, (need, "desc"))
            ids.update(dict.fromkeys(new[:room], query_id))
        self.found_any = bool(ids)
        return ids

    async def _post_search(self, body: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        url = trade_price.SEARCH_URL.format(league=quote(self._link["league"]))
        found, error = await trade_price._request(
            self._guard, "search", functools.partial(self._client.post, url, json=body), self._link
        )
        return found or {}, error

    def _too_complex(self, error: dict[str, Any]) -> bool:
        return "too complex" in str(error.get("detail") or "").lower() and self._guard.wait_needed("search", 1) <= 0

    async def fetch(self, ids: dict[str, str]) -> list[dict[str, Any]]:
        """The listings behind the ids, in batches the site accepts."""
        listings: list[dict[str, Any]] = []
        for query_id in dict.fromkeys(ids.values()):
            own = [i for i, search in ids.items() if search == query_id]
            for start in range(0, len(own), trade_price.FETCH_BATCH):
                if listings and self._guard.wait_needed("fetch", 1) > 0:
                    self.partial = True
                    return listings
                batch = own[start : start + trade_price.FETCH_BATCH]
                url = trade_price.FETCH_URL.format(ids=",".join(batch), query_id=query_id)
                got, error = await trade_price._request(
                    self._guard, "fetch", functools.partial(self._client.get, url), self._link
                )
                if error:
                    if not listings:
                        raise _LookupEnded(**error)
                    self.partial = True
                    return listings
                found = (got or {}).get("result")
                listings.extend(x for x in (found if isinstance(found, list) else []) if isinstance(x, dict))
        return listings


async def _live_listings(
    link: dict[str, Any], mods: list[dict[str, Any]], limit: int
) -> tuple[list[dict[str, Any]], _SiteLookup]:
    guard = trade_price.GUARD
    fetches = math.ceil(limit / trade_price.FETCH_BATCH)
    try:
        await _wait_for_rate_limit(guard, fetches)
        async with trade_price._lock, trade_price._process_lock(guard):
            guard.load()
            try:
                if (wait := _waiting_time(guard, fetches)) > 0:
                    raise _rate_limited(wait, "Rate limit guard paused live lookup")
                async with httpx.AsyncClient(headers=HEADERS, timeout=trade_price.REQUEST_TIMEOUT_SECONDS) as client:
                    guard.record_check()
                    site = _SiteLookup(client, guard, link, limit)
                    ids = await site.search(link["query"]["query"], mods)
                    return await site.fetch(ids), site
            finally:
                guard.save()
    except trade_price.LockBusy:
        raise _LookupEnded("busy", "Another trade lookup is currently running. Try again in a few seconds.") from None


async def _pick_target(build_xml: str, audit: dict[str, Any], slot: str | None) -> dict[str, Any]:
    """The slot to look for: the given one, else the one with the biggest gain."""
    found = await asyncio.to_thread(find_upgrades, audit, functools.partial(pob_engine.try_mods, build_xml), None)
    if not slot:
        if not found:
            raise _LookupEnded("no_upgrades_found", "PoB2 found no worthwhile upgrade targets.")
        return found[0]
    name = slot_in_active_set(audit, resolve_pob_slot(slot))
    known = next((u for u in found if u.get("pob_slot") == name), None)
    return known or {"slot": POB_TO_PAPERDOLL_ALL_SETS.get(name, name), "pob_slot": name, "current": ""}


async def _judge_all(
    build_xml: str, listings: list[dict[str, Any]], target: dict[str, Any], audit: dict[str, Any], budget: _Budget, link: dict[str, Any]
) -> list[dict[str, Any]]:
    """PoB2's verdict on each listing it can compare in the target slot."""
    foreign = any(listing_price(entry)[1] not in ("", budget.currency) for entry in listings)
    rates_fit = await exchange_rates.load(link["league"]) if foreign else True
    judged: list[dict[str, Any]] = []
    engine_error = ""
    for entry in listings:
        answer = await asyncio.to_thread(pob_engine.compare_item, build_xml, listing_to_item_text(entry))
        if not answer:
            engine_error = str(getattr(pob_engine, "last_error", "") or "").strip()
            continue
        # Only the slot being upgraded: a ring's numbers in the other ring slot answer another question
        after = next((s.get("stats") for s in answer.get("slots") or [] if s.get("slot") == target["pob_slot"]), None)
        if not isinstance(after, dict):
            continue
        verdict = judge_listing(
            entry,
            answer.get("base") or audit.get("base") or {},
            after,
            dps_stat=str(audit.get("dps_stat") or "CombinedDPS"),
            budget_currency=budget.currency,
            budget=budget.per_slot,
            rates_fit=rates_fit,
        )
        judged.append({**verdict, "direct_trade_url": direct_item_url(link["league"], entry, link["query"]["query"])})
    if judged:
        return judged
    # Listings were found but none could be judged: that is a failure, not "nothing for sale"
    if not listings:
        raise _LookupEnded("listings_gone", "The matching listings were sold or removed before PoB2 could check them. Try again.")
    reason = engine_error or f"PoB2 has no {target['pob_slot']} slot for these items in this build"
    raise _LookupEnded(
        "comparison_failed", f"Found {len(listings)} listing(s), but PoB2 could not compare any of them: {reason}"
    )


def _retry_options(instant_buyout_only: bool, weight_relax_factor: float, min_weight: Any) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    if instant_buyout_only:
        options.append(
            {
                "action": "include_whispers",
                "label": "Retry incl. whisper trades",
                "description": "Same strict weight, Spirit/Res & budget — opt in to normal online listings.",
            }
        )
    if weight_relax_factor >= 0.999 and min_weight:
        options.append(
            {
                "action": "relax_weights",
                "label": "Retry with 10% lower min weight",
                "factor": 0.90,
                "description": "Keeps Spirit/Res & budget; PoB2 still filters out downgrades.",
            }
        )
    return options


def _no_winner_message(judged: list[dict[str, Any]], runner_ups: list[dict[str, Any]]) -> str:
    if runner_ups:
        return (
            f"Checked {len(judged)} listing(s): every upgrade among them breaks a resistance cap, Spirit or an "
            "attribute requirement, so there is no winner. The runner-ups say what each one breaks."
        )
    return f"Checked {len(judged)} listing(s), but none were a net PoB2 upgrade over your current item."


async def find_best_live_upgrades(
    build_xml: str,
    *,
    total_budget: float,
    currency: str = "divine",
    slot: str | None = None,
    weights: str | list[dict[str, Any]] | None = None,
    max_per_item: float | None = None,
    max_candidates: int = MAX_CANDIDATES,
    league: str | None = None,
    instant_buyout_only: bool = True,
    required_stats: list[str] | None = None,
    auto_constraints: bool = True,
    guide_slot: dict[str, Any] | None = None,
    weight_relax_factor: float = 1.0,
) -> dict[str, Any]:
    """Fetch real PoB2-weighted trade2 listings and rank them in headless PoB2 by gain per currency."""
    if not trade_price.price_check_enabled():
        return {"error": "price_check_disabled", "message": trade_price.DISABLED_MESSAGE}
    known: dict[str, Any] = {}  # what an answer without a result can still tell
    try:
        budget = _Budget.of(total_budget, currency, max_per_item)
        # Every PoB2 call is a blocking LuaJIT round-trip; in worker threads one lookup (up to 20
        # items) never freezes chat streaming or other requests.
        audit = await asyncio.to_thread(pob_engine.audit_items, build_xml)
        if not audit:
            raise _LookupEnded("pob_audit_failed", "PoB2 could not audit the items of this build.")
        dps_stat = str(audit.get("dps_stat") or "CombinedDPS")
        if not weights:
            # Search for what the listings are ranked by (see ``score``): damage and effective HP alike.
            # Without damage in PoB2 a DPS weight would only add noise.
            weights = "TotalDPS:1.0,TotalEHP:1.0" if (audit.get("base") or {}).get(dps_stat) else "TotalEHP:1.0"
        target = await _pick_target(build_xml, audit, slot)
        link = await generate_pob_trade_link(
            build_xml,
            target["pob_slot"],
            weights=weights,
            max_price=budget.per_slot,
            currency=budget.currency,
            league=league,
            instant_buyout_only=instant_buyout_only,
            required_stats=required_stats,
            auto_constraints=auto_constraints,
            audit=audit,
            weight_relax_factor=weight_relax_factor,
        )
        if not link.get("ok"):
            raise _LookupEnded("pob_trade_query_failed", str(link.get("error") or "Could not generate PoB2 trade query."))
        known = {
            "slot": target["slot"],
            "weighted_trade_url": link["url"],
            "applied_constraints": link.get("applied_constraints") or [],
        }
        query = link["query"]["query"]
        rolls = await _typical_rolls(audit, target["pob_slot"], _category(query))
        relax = max(MIN_WEIGHT_RELAX, min(1.0, float(weight_relax_factor or 1.0)))
        limit = max(1, min(int(max_candidates or MAX_CANDIDATES), MAX_CANDIDATES))
        listings, site = await _live_listings(link, _live_mod_filters(query, rolls, relax=relax), limit)
        result = {
            **known,
            "current": target["current"],
            "min_weight": link.get("min_weight"),
            "weight_relax_factor": weight_relax_factor,
            "instant_buyout_only": instant_buyout_only,
            "budget_plan": budget.plan(),
            "guide_slot": guide_slot,
            "disclosure": trade_price.DISCLOSURE,
        }
        if not site.found_any:
            return {
                **result,
                "winner": None,
                "runner_ups": [],
                "empty_reason": "no_instant_buyout_matches" if instant_buyout_only else "no_matches",
                "retry_options": _retry_options(instant_buyout_only, weight_relax_factor, link.get("min_weight")),
                "message": (
                    f"No strict {'instant-buyout ' if instant_buyout_only else ''}listings matched "
                    f"within {budget.per_slot:g} {budget.currency}."
                ),
            }
        known["live_search_url"] = site.search_url
        judged = await _judge_all(build_xml, listings, target, audit, budget, link)
    except _LookupEnded as ended:
        return {**known, **ended.answer}
    winner, runner_ups = rank_listings(judged)
    return {
        **result,
        "partial": site.partial,
        "live_search_url": site.search_url,
        "sort_hint": SORT_HINT,
        "paste_tip": PASTE_TIP,
        "evaluated_count": len(judged),
        "dps_stat": dps_stat,
        "winner": winner,
        "runner_ups": runner_ups,
        "message": None if winner else _no_winner_message(judged, runner_ups),
    }


def _category(query: dict[str, Any]) -> str | None:
    """The item class a trade query asks for."""
    part: Any = query
    for key in ("filters", "type_filters", "filters", "category", "option"):
        part = part.get(key) if isinstance(part, dict) else None
    return part
