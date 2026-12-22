"""What divine, exalted and chaos orbs are worth to each other, from poe.ninja.

Used to compare listings that are priced in different currencies. Best effort: without rates a
comparison leaves the other currencies unconverted.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RATES_URL = "https://poe.ninja/poe2/api/economy/exchange/current/overview"
_HEADERS = {"User-Agent": "path-of-assistant/1.0 (exchange rates)", "Accept": "application/json"}
_TIMEOUT_SECONDS = 8.0
_KEEP_SECONDS = 3600.0
# A price site that is down is not asked again for every lookup
_RETRY_SECONDS = 300.0

_NAMES = {
    "div": "divine",
    "divines": "divine",
    "ex": "exalted",
    "exalt": "exalted",
    "c": "chaos",
}


def _name(currency: str) -> str:
    key = (currency or "").strip().lower()
    return _NAMES.get(key, key)


def orbs_per_divine(core: Any) -> dict[str, float]:
    """Orbs one divine buys, from poe.ninja's ``core`` block. Empty when it has no usable divine rate.

    The rates are relative to the league's ``primary`` currency: divine in a trade league, exalted
    in Standard.
    """
    if not isinstance(core, dict):
        return {}
    rates = {**(core.get("rates") or {}), str(core.get("primary") or "divine"): 1.0}
    try:
        values = {_name(currency): float(rate) for currency, rate in rates.items()}
    except (TypeError, ValueError):
        return {}
    divine = values.get("divine", 0.0)
    if not divine > 0:
        return {}
    return {currency: value / divine for currency, value in values.items() if value > 0}


class ExchangeRates:
    """The rates of one league at a time: a divine is worth 300 exalted in one and 24 in the next."""

    def __init__(self) -> None:
        self._league = ""
        self._per_divine: dict[str, float] = {}
        self._read_at = -math.inf
        self._failed_at = -math.inf

    async def load(self, league: str) -> bool:
        """Get the rates of ``league`` ready for ``convert``. False when there are none."""
        now = time.monotonic()
        have = league == self._league and bool(self._per_divine)
        if (have and now - self._read_at < _KEEP_SECONDS) or now - self._failed_at < _RETRY_SECONDS:
            return have
        try:
            async with httpx.AsyncClient(headers=_HEADERS, timeout=_TIMEOUT_SECONDS) as client:
                answer = await client.get(RATES_URL, params={"league": league, "type": "Currency"})
                answer.raise_for_status()
                data = answer.json()
            rates = orbs_per_divine(data.get("core") if isinstance(data, dict) else None)
        except (httpx.HTTPError, ValueError) as exc:
            logger.info("No exchange rates for %s: %s", league, exc)
            rates = {}
        if not rates:
            self._failed_at = now
            return have
        self._league, self._per_divine, self._read_at = league, rates, now
        return True

    def convert(self, amount: float | None, currency: str, wanted: str) -> float | None:
        """``amount`` in ``wanted`` orbs. None without a price or when a rate is unknown."""
        if amount is None or not (math.isfinite(amount) and amount > 0):
            return None
        source, target = _name(currency), _name(wanted)
        if source == target:
            return amount
        if source not in self._per_divine or target not in self._per_divine:
            return None
        return amount / self._per_divine[source] * self._per_divine[target]


exchange_rates = ExchangeRates()
