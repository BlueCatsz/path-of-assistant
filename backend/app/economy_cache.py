"""Offline poe.ninja economy cache for PoE 2 uniques, currency, and mismatch logging.

Inspired by poe2-triage: resolves unique/currency baseline prices from a locally cached
poe.ninja snapshot (60-min TTL) before touching GGG's live trade2 API. Rare gear upgrades
always stay strictly online through PoB2 + live trade2 so prices are never hallucinated.
"""

from __future__ import annotations

import json
import logging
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
MISMATCH_LOG_PATH = _DATA_DIR / "debug_turns.jsonl"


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
    target = log_path or MISMATCH_LOG_PATH
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "event": "LOCAL_VS_LIVE_MISMATCH",
        "item": item_name,
        "local_poe_ninja_div": round(local_div, 4),
        "live_trade2_div": round(live_div, 4),
        "divergence_ratio": round(ratio, 2),
        "context": context,
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except OSError as exc:
        logger.debug("Could not write mismatch log: %s", exc)
        return False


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
        self.updated_at = float(payload.get("updated_at") or 0.0)
        self.source = str(payload.get("source") or "disk")
        self.league = str(payload.get("league") or self.league)
        c_rate = float(payload.get("chaos_per_div") or 0.0)
        e_rate = float(payload.get("exalted_per_div") or 0.0)
        self._index_entries(entries, c_rate, e_rate)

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
                rates = (data.get("core") or {}).get("rates") or {}
                c_rate = float(rates.get("chaos") or 0.0)
                e_rate = float(rates.get("exalted") or 0.0)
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
                                "div_value": float(pv),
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
                    rates = (data.get("core") or {}).get("rates") or {}
                    if rates.get("chaos"):
                        c_rate = float(rates["chaos"])
                    if rates.get("exalted"):
                        e_rate = float(rates["exalted"])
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
                                    "div_value": float(pv),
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
