"""Offline poe.ninja economy cache for PoE 2 uniques, currency, and mismatch logging.

Inspired by poe2-triage: resolves unique/currency baseline prices from a locally cached
poe.ninja snapshot (60-min TTL) before touching GGG's live trade2 API. Rare gear upgrades
always stay strictly online through PoB2 + live trade2 so prices are never hallucinated.
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

DEFAULT_CACHE_TTL_SECONDS = 3600  # 60 minutes
DEFAULT_LEAGUE = "Conquerors of Wraeclast"
OVERVIEW_URL = "https://poe.ninja/poe2/api/economy/temp/overviewData.json"
DIRECT_EXCHANGE_URL = (
    "https://poe.ninja/poe2/api/economy/exchange/current/overview?league={league}&type={cat}"
)
DIRECT_EXCHANGE_TYPES = ("Currency", "Fragments", "Runes", "SoulCores")
USER_AGENT = "path-of-assistant/1.0 (poe.ninja offline cache)"

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_CACHE_PATH = _DATA_DIR / "economy_cache.json"


@dataclass(frozen=True)
class PriceEntry:
    name: str
    variant: str
    category: str
    div_value: float
    chaos_value: float
    exalted_value: float
    details_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "variant": self.variant,
            "category": self.category,
            "div_value": round(self.div_value, 4),
            "chaos_value": round(self.chaos_value, 2),
            "exalted_value": round(self.exalted_value, 1),
            "details_id": self.details_id,
        }


def log_price_mismatch(
    *,
    item_name: str,
    local_div: float,
    live_div: float,
    context: str = "",
    ratio_threshold: float = 2.0,
    log_path: Path | None = None,
) -> bool:
    """Append a LOCAL_VS_LIVE_MISMATCH line when cached poe.ninja and live trade2 diverge sharply.

    Returns True when a mismatch was logged. Never raises on I/O errors.
    """
    if local_div <= 0 or live_div <= 0:
        return False
    ratio = max(local_div / live_div, live_div / local_div)
    if ratio < ratio_threshold:
        return False
    if os.environ.get("POA_DEBUG_TURNS", "1") == "0":
        return False
    record = {
        "event": "LOCAL_VS_LIVE_MISMATCH",
        "item": item_name,
        "local_poe_ninja_div": round(local_div, 4),
        "live_trade2_div": round(live_div, 4),
        "divergence_ratio": round(ratio, 2),
        "context": context,
    }
    if log_path is None:
        # Same opt-in switch, size rotation and write lock as the per-turn trace log, so live
        # lookups never write to backend/data/debug_turns.jsonl unless DEBUG_TRACE_LOG=true.
        from app import debug_trace

        return debug_trace.record_turn(record)
    target = log_path
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **record}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except OSError as exc:
        logger.debug("Could not write mismatch log: %s", exc)
        return False


_CURRENCY_KEYS = {
    "div": "divine",
    "divine": "divine",
    "divines": "divine",
    "ex": "exalted",
    "exalt": "exalted",
    "exalted": "exalted",
    "c": "chaos",
    "chaos": "chaos",
}


def _currency_key(currency: str | None) -> str:
    cur = (currency or "").strip().lower()
    return _CURRENCY_KEYS.get(cur, cur)


def _per_divine(core: Any) -> tuple[float, float, float] | None:
    """(divines per price unit, chaos per divine, exalted per divine) of a poe.ninja ``core`` block.

    Prices and rates are relative to the league's ``primary`` currency: divine in a trade league,
    exalted in Standard. None when the divine's rate is missing.
    """
    core = core if isinstance(core, dict) else {}
    primary = str(core.get("primary") or "divine")
    rates = {**(core.get("rates") or {}), primary: 1.0}
    divine = float(rates.get("divine") or 0.0)
    if divine <= 0:
        return None
    return divine, float(rates.get("chaos") or 0.0) / divine, float(rates.get("exalted") or 0.0) / divine


class EconomyCache:
    """Thread-safe local disk cache for poe.ninja PoE 2 unique and currency values."""

    def __init__(
        self,
        cache_path: Path | None = None,
        *,
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
        league: str = DEFAULT_LEAGUE,
    ) -> None:
        self.cache_path = cache_path or DEFAULT_CACHE_PATH
        self.ttl_seconds = ttl_seconds
        self.league = league
        self._lock = threading.Lock()
        self._by_name: dict[str, PriceEntry] = {}
        self._by_name_variant: dict[tuple[str, str], PriceEntry] = {}
        self.chaos_per_div: float = 0.0
        self.exalted_per_div: float = 0.0
        self.updated_at: float = 0.0
        self.source: str = ""
        self.last_error: str = ""
        self._load_disk_cache()

    @property
    def is_stale(self) -> bool:
        return (not self._by_name) or (time.time() - self.updated_at > self.ttl_seconds)

    def _index_entries(
        self, raw_entries: list[dict[str, Any]], chaos_per_div: float, exalted_per_div: float
    ) -> None:
        by_name: dict[str, PriceEntry] = {}
        by_nv: dict[tuple[str, str], PriceEntry] = {}
        for row in raw_entries:
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            try:
                div_val = float(row.get("div_value") or 0.0)
            except (TypeError, ValueError):
                continue
            variant = str(row.get("variant") or "").strip()
            entry = PriceEntry(
                name=name,
                variant=variant,
                category=str(row.get("category") or "Unknown"),
                div_value=div_val,
                chaos_value=div_val * chaos_per_div if chaos_per_div > 0 else 0.0,
                exalted_value=div_val * exalted_per_div if exalted_per_div > 0 else 0.0,
                details_id=str(row.get("details_id") or ""),
            )
            nk = name.lower()
            vk = variant.lower()
            if vk:
                by_nv[(nk, vk)] = entry
            # Keep highest-priced entry when a name appears in multiple categories
            prev = by_name.get(nk)
            if prev is None or entry.div_value > prev.div_value:
                by_name[nk] = entry

        with self._lock:
            self._by_name = by_name
            self._by_name_variant = by_nv
            self.chaos_per_div = chaos_per_div
            self.exalted_per_div = exalted_per_div

    def _load_disk_cache(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        entries = payload.get("entries")
        if not isinstance(entries, list):
            return
        # The cache is built at import time: a hand-edited or half-written file must never crash startup.
        try:
            updated_at = float(payload.get("updated_at") or 0.0)
            c_rate = float(payload.get("chaos_per_div") or 0.0)
            e_rate = float(payload.get("exalted_per_div") or 0.0)
        except (TypeError, ValueError):
            return
        self.updated_at = updated_at
        self.source = str(payload.get("source") or "disk")
        self.league = str(payload.get("league") or self.league)
        self._index_entries([e for e in entries if isinstance(e, dict)], c_rate, e_rate)

    def _save_disk_cache(
        self, raw_entries: list[dict[str, Any]], chaos_per_div: float, exalted_per_div: float
    ) -> None:
        payload = {
            "league": self.league,
            "source": self.source,
            "updated_at": self.updated_at,
            "chaos_per_div": chaos_per_div,
            "exalted_per_div": exalted_per_div,
            "entries": raw_entries,
        }
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            tmp.replace(self.cache_path)
        except OSError as exc:
            logger.debug("Could not save economy cache: %s", exc)

    def lookup(self, name: str, base: str = "") -> PriceEntry | None:
        """Look up a cached poe.ninja price offline (0 network calls)."""
        nk = (name or "").strip().lower()
        bk = (base or "").strip().lower()
        with self._lock:
            if nk and bk and (nk, bk) in self._by_name_variant:
                return self._by_name_variant[(nk, bk)]
            if nk and nk in self._by_name:
                return self._by_name[nk]
            if bk and bk in self._by_name:
                return self._by_name[bk]
        return None

    def to_divine(self, amount: float, currency: str) -> float | None:
        """Convert a currency amount to divine orbs using cached exchange rates (None if unknown)."""
        cur = (currency or "").strip().lower()
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(amount):
            return None
        if amount <= 0:
            return 0.0
        if cur in {"div", "divine", "divines"}:
            return amount
        with self._lock:
            if cur in {"c", "chaos"} and self.chaos_per_div > 0:
                return amount / self.chaos_per_div
            if cur in {"ex", "exalt", "exalted"} and self.exalted_per_div > 0:
                return amount / self.exalted_per_div
        return None

    def convert(self, amount: float, from_currency: str, to_currency: str) -> float | None:
        """Convert between divine / exalted / chaos using cached rates (None when a rate is unknown)."""
        if _currency_key(from_currency) == _currency_key(to_currency) and _currency_key(from_currency):
            try:
                return float(amount)
            except (TypeError, ValueError):
                return None
        in_div = self.to_divine(amount, from_currency)
        one_target_in_div = self.to_divine(1.0, to_currency)
        if in_div is None or not one_target_in_div:
            return None
        return in_div / one_target_in_div

    async def refresh(self, league: str | None = None, *, timeout: float = 10.0) -> tuple[bool, str]:
        """Fetch latest PoE 2 prices from poe.ninja and update the local disk cache."""
        target_league = league or self.league
        league_enc = quote(target_league)
        raw_entries: list[dict[str, Any]] = []
        c_rate = 0.0
        e_rate = 0.0
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}

        async with httpx.AsyncClient(headers=headers, timeout=timeout, follow_redirects=True) as client:
            try:
                resp = await client.get(OVERVIEW_URL)
                resp.raise_for_status()
                data = resp.json()
                in_divines = _per_divine(data.get("core"))
                if in_divines is None:
                    raise ValueError("no divine rate")
                unit, c_rate, e_rate = in_divines
                for ov in data.get("overviews") or []:
                    ov_type = str(ov.get("type") or "Unknown")
                    for line in ov.get("lines") or []:
                        pv = line.get("primaryValue")
                        if pv is None:
                            continue
                        raw_entries.append(
                            {
                                "name": line.get("name") or "",
                                "variant": line.get("variant") or "",
                                "category": ov_type,
                                "div_value": float(pv) * unit,
                                "details_id": line.get("detailsId") or "",
                            }
                        )
                if raw_entries:
                    self.league = target_league
                    self.source = "poe.ninja (overviewData.json)"
                    self.updated_at = time.time()
                    self.last_error = ""
                    self._index_entries(raw_entries, c_rate, e_rate)
                    self._save_disk_cache(raw_entries, c_rate, e_rate)
                    return True, f"Cached {len(self._by_name)} poe.ninja prices."
            except Exception as exc:
                self.last_error = f"overviewData.json: {exc}"

            for cat in DIRECT_EXCHANGE_TYPES:
                url = DIRECT_EXCHANGE_URL.format(league=league_enc, cat=quote(cat))
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    data = resp.json()
                    in_divines = _per_divine(data.get("core"))
                    if in_divines is None:
                        raise ValueError("no divine rate")
                    unit = in_divines[0]
                    c_rate = in_divines[1] or c_rate
                    e_rate = in_divines[2] or e_rate
                    id_to_name = {
                        it["id"]: it.get("name", "")
                        for it in (data.get("items") or [])
                        if isinstance(it, dict) and "id" in it
                    }
                    for line in data.get("lines") or []:
                        name = id_to_name.get(line.get("id", ""), "")
                        pv = line.get("primaryValue")
                        if name and pv is not None:
                            raw_entries.append(
                                {
                                    "name": name,
                                    "variant": "",
                                    "category": cat,
                                    "div_value": float(pv) * unit,
                                    "details_id": line.get("id", ""),
                                }
                            )
                except Exception as exc:
                    self.last_error = f"poe.ninja/{cat}: {exc}"

        if raw_entries:
            self.league = target_league
            self.source = "poe.ninja (direct exchange)"
            self.updated_at = time.time()
            self.last_error = ""
            self._index_entries(raw_entries, c_rate, e_rate)
            self._save_disk_cache(raw_entries, c_rate, e_rate)
            return True, f"Cached {len(self._by_name)} exchange prices."

        return False, f"poe.ninja offline ({self.last_error or 'unreachable'})"

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "league": self.league,
                "source": self.source,
                "entries": len(self._by_name),
                "chaos_per_div": round(self.chaos_per_div, 2) if self.chaos_per_div else None,
                "exalted_per_div": round(self.exalted_per_div, 1) if self.exalted_per_div else None,
                "updated_at": self.updated_at or None,
                "stale": self.is_stale,
                "last_error": self.last_error or None,
            }


economy_cache = EconomyCache()
