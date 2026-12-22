"""PoB2's weighted search for a slot: what goes in, and what happens to the query before it becomes a link."""

from __future__ import annotations

import asyncio
import base64
import gzip
import json

import pytest

from app import pob_trade_query as ptq
from tests.test_live_upgrades import _fake_stats_data


@pytest.fixture
def pob2(monkeypatch):
    """PoB2 and the trade site's word lists in memory. ``answer`` is what PoB2 returns, ``asked`` how it was called."""

    class Fake:
        answer: dict | None = None
        asked: dict = {}
        audit: dict | None = {
            "base": {"Spirit": 100, "SpiritUnreserved": 0},
            "slots": [{"slot": "Weapon 1 Swap"}, {"slot": "Amulet", "without": {"Spirit": 55, "SpiritUnreserved": -45}}],
        }

    fake = Fake()
    fake.answer = {
        "ok": True,
        "stat_count": 30,
        "min_weight": 100.0,
        "query": {
            "status": {"option": "securable"},
            "filters": {"misc_filters": {"filters": {"mirrored": False, "corrupted": True}}},
            "stats": [
                {"type": "weight", "value": {"min": 100.0},
                 "filters": [{"id": f"s{i}", "value": {"weight": i}} for i in range(30)]},
                {"type": "and", "filters": []},
            ],
        },
    }

    def trade_query(_xml, slot, **options):
        fake.asked = {"slot": slot, **options}
        return fake.answer

    async def trade_data():
        return {"stats": _fake_stats_data(), "items": [],
                "leagues": [{"id": "Hardcore Test", "realm": "poe2"}, {"id": "Test", "realm": "poe2"}]}

    monkeypatch.setattr(ptq.pob_engine, "trade_query", trade_query)
    monkeypatch.setattr(ptq.pob_engine, "audit_items", lambda _xml: fake.audit)
    monkeypatch.setattr(ptq, "load_trade_data", trade_data)
    return fake


def _link(slot="Amulet", **options):
    return asyncio.run(ptq.generate_pob_trade_link("<x/>", slot, **options))


def test_the_link_holds_pob2s_query_and_what_the_build_must_keep(pob2):
    link = _link(max_price=5, required_stats=["pseudo:+30% total to Fire Resistance", "no such mod"])
    assert link["ok"] and link["league"] == "Test" and link["currency"] == "divine"
    assert link["applied_constraints"][0] == "Keep current Spirit (+45)" and "no such mod" not in link["applied_constraints"]
    assert pob2.asked["slot"] == "Amulet" and pob2.asked["max_price"] == 5
    assert pob2.asked["trade_type_index"] == 1 and pob2.asked["stat_weights"] == [{"stat": "TotalDPS", "weightMult": 1.0}]

    query = link["query"]["query"]
    assert query["filters"]["misc_filters"]["filters"] == {"mirrored": {"option": "false"}, "corrupted": {"option": "true"}}
    weighted, spirit = query["stats"]
    assert spirit["type"] == "count" and {f["value"]["min"] for f in spirit["filters"]} == {45}
    # Two of the sixteen places go to the Spirit mods; the lowest weights had to leave
    assert [f["id"] for f in weighted["filters"]][:2] == ["s29", "s28"] and len(weighted["filters"]) == 14
    token = link["url"].rsplit("/", 1)[1]
    assert json.loads(gzip.decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))) == query


def test_a_retry_lowers_pob2s_minimum_but_only_so_far(pob2):
    assert (_link()["min_weight"], _link()["weight_relax_factor"]) == (100.0, 1.0)
    pob2.answer["query"]["stats"][0]["value"]["min"] = 100.0
    relaxed = _link(weight_relax_factor=0.9)
    assert (relaxed["min_weight"], relaxed["base_min_weight"]) == (90.0, 100.0)
    assert relaxed["query"]["query"]["stats"][0]["value"]["min"] == 90.0
    assert _link(weight_relax_factor=0.1)["min_weight"] == 75.0


def test_a_weapon_is_looked_up_in_the_set_the_build_uses(pob2):
    assert _link("crossbow", auto_constraints=False, instant_buyout_only=False, league=" Standard ")["league"] == "Standard"
    assert pob2.asked["slot"] == "Weapon 1 Swap" and pob2.asked["trade_type_index"] == 2


@pytest.mark.parametrize("answer", [None, {"ok": False, "error": "no such slot"}, {"ok": True, "query": "?"}])
def test_no_query_from_pob2_is_an_error(pob2, answer):
    pob2.answer = answer
    link = _link()
    assert link["ok"] is False and link["error"] == ((answer or {}).get("error") or "pob_trade_query_failed")


@pytest.mark.parametrize("raw, expected", [
    (None, [("TotalDPS", 1.0)]),
    ("", [("TotalDPS", 1.0)]),
    ("dps, EHP:0.5, ,Life:0,Mana:-1", [("CombinedDPS", 1.0), ("TotalEHP", 0.5)]),
    ([{"stat": "fire res", "weightMult": "2"}, {"stat": "Life"}, {"weightMult": 3}, "junk"], [("FireResist", 2.0), ("Life", 1.0)]),
])
def test_stat_weights_from_text_or_a_list(raw, expected):
    assert [(w["stat"], w["weightMult"]) for w in ptq.parse_stat_weights(raw)] == expected
