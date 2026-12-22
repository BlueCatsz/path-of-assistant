"""Exchange rates: read once per league and hour, and never those of another league."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app import exchange_rates as module
from app.exchange_rates import ExchangeRates, orbs_per_divine

# poe.ninja's answers of 2026-12-22, without the item lists
CORES = {
    "Conquerors of Wraeclast": {"primary": "divine", "rates": {"exalted": 303.1, "chaos": 28.28}},
    "Standard": {"primary": "exalted", "rates": {"divine": 0.04251, "chaos": 0.3529}},
}


@pytest.fixture
def site(monkeypatch):
    """A price site in memory: ``asked`` lists the leagues, ``down`` makes it fail."""

    class Site:
        asked: list[str] = []
        down = False

    state = Site()
    state.asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        league = request.url.params["league"]
        state.asked.append(league)
        return httpx.Response(503) if state.down else httpx.Response(200, json={"core": CORES.get(league)})

    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    return state


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    return now


def test_each_league_gets_its_own_rates(site, clock):
    rates = ExchangeRates()
    assert rates.convert(1, "divine", "exalted") is None
    assert asyncio.run(rates.load("Conquerors of Wraeclast"))
    assert rates.convert(1, "div", "exalted") == pytest.approx(303.1)
    assert rates.convert(606.2, "ex", "divine") == pytest.approx(2)
    assert rates.convert(28.28, "chaos", "exalted") == pytest.approx(303.1)
    assert asyncio.run(rates.load("Standard"))
    assert rates.convert(1, "divine", "exalted") == pytest.approx(23.52, abs=0.01)
    assert site.asked == ["Conquerors of Wraeclast", "Standard"]


def test_rates_are_kept_for_an_hour_and_a_dead_site_is_left_alone(site, clock):
    rates = ExchangeRates()
    assert asyncio.run(rates.load("Standard")) and asyncio.run(rates.load("Standard"))
    assert len(site.asked) == 1
    clock[0] += 3601
    site.down = True
    assert asyncio.run(rates.load("Standard"))  # an hour old is better than none
    assert not asyncio.run(rates.load("Conquerors of Wraeclast"))  # but another league's are wrong
    assert len(site.asked) == 2
    clock[0] += 301
    site.down = False
    assert asyncio.run(rates.load("Conquerors of Wraeclast")) and len(site.asked) == 3


def test_a_price_without_a_rate_is_not_converted():
    rates = ExchangeRates()
    assert rates.convert(3, "divine", "div") == 3
    for amount, currency in ((5, "mirror"), (None, "divine"), (0, "divine"), (float("nan"), "divine")):
        assert rates.convert(amount, currency, "exalted") is None


@pytest.mark.parametrize("core", [None, [], {}, {"primary": "exalted", "rates": {}}, {"rates": {"exalted": "many"}},
                                  {"primary": "exalted", "rates": {"divine": 0}}])
def test_an_answer_without_a_divine_rate_gives_no_rates(core):
    assert orbs_per_divine(core) in ({}, {"divine": 1.0})
