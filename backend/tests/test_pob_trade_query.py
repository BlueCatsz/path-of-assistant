"""PoB2's weighted search for a slot: what goes in, and what happens to the query before it becomes a link."""

from __future__ import annotations

import asyncio
import base64
import gzip
import json

import pytest

from app import pob_trade_query as ptq
from app.pob_engine import PobEngine, find_pob2_install
from tests.test_live_upgrades import _fake_stats_data
from tests.test_weighted_trade import _build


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

    def trade_weights(_xml, slot, stat_weights, max_level, **options):
        fake.asked = {"slot": slot, "stat_weights": stat_weights, "max_level": max_level, **options}
        return fake.answer

    async def trade_data():
        return {"stats": _fake_stats_data(), "items": [],
                "leagues": [{"id": "Hardcore Test", "realm": "poe2"}, {"id": "Test", "realm": "poe2"}]}

    monkeypatch.setattr(ptq.pob_engine, "trade_weights", trade_weights)
    monkeypatch.setattr(ptq.pob_engine, "available", lambda: True)
    monkeypatch.setattr(ptq.pob_engine, "audit_items", lambda _xml: fake.audit)
    monkeypatch.setattr(ptq, "load_trade_data", trade_data)
    return fake


def _link(slot="Amulet", **options):
    return asyncio.run(ptq.generate_pob_trade_link("<x/>", slot, **options))


def test_the_link_holds_pob2s_query_and_what_the_build_must_keep(pob2):
    link = _link(max_price=5, required_stats=["pseudo:+30% total to Fire Resistance", "no such mod"])
    assert link["ok"] and link["league"] == "Test" and link["currency"] == "divine" and link["stat_count"] == 30
    assert link["applied_constraints"][0] == "Keep current Spirit (+45)" and "no such mod" not in link["applied_constraints"]
    assert pob2.asked["slot"] == "Amulet" and pob2.asked["max_price"] == 5
    assert pob2.asked["trade_type"] == 1 and pob2.asked["stat_weights"] == [{"stat": "TotalDPS", "weightMult": 1.0}]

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
    assert pob2.asked["slot"] == "Weapon 1 Swap" and pob2.asked["trade_type"] == 2


@pytest.mark.parametrize("answer, code", [
    (None, "engine_error"), ({"ok": True, "query": "?"}, "engine_error"),
    ({"ok": True, "unavailable": "empty_slot"}, "empty_slot"), ({"ok": True, "unavailable": "new code"}, "new code"),
])
def test_no_query_from_pob2_says_why(pob2, answer, code):
    pob2.answer = answer
    link = _link()
    assert link["ok"] is False and link["error"] == code and link["message"].endswith(".")


@pytest.mark.parametrize("raw, expected", [
    (None, [("TotalDPS", 1.0)]),
    ("", [("TotalDPS", 1.0)]),
    ("dps, EHP:0.5, ,Life:0,Mana:-1", [("CombinedDPS", 1.0), ("TotalEHP", 0.5)]),
    ([{"stat": "fire res", "weightMult": "2"}, {"stat": "Life"}, {"weightMult": 3}, "junk"], [("FireResist", 2.0), ("Life", 1.0)]),
])
def test_stat_weights_from_text_or_a_list(raw, expected):
    assert [(w["stat"], w["weightMult"]) for w in ptq.parse_stat_weights(raw)] == expected


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
def test_real_pob2_asks_only_for_items_the_character_can_wear(monkeypatch):
    """Also in a slot that is still empty; an empty hand has no item class to look for."""
    engine = PobEngine()
    monkeypatch.setattr(ptq, "pob_engine", engine)
    build = _build("Sorceress", "Spark", ("Weapon 1", "Rarity: RARE\nStick\nAttuned Wand\nImplicits: 0\n30% increased Spell Damage"))
    try:
        for slot, level in (("Weapon 1", None), ("Ring 1", None), ("Ring 1", 30)):
            link = asyncio.run(ptq.generate_pob_trade_link(build, slot, max_level=level, max_price=3, currency="exalted"))
            assert link["ok"], link
            assert link["status"] == "securable" and link["stat_count"] >= 8
            filters = link["query"]["query"]["filters"]
            assert filters["req_filters"]["filters"]["lvl"]["max"] == (level or 60)
            assert filters["trade_filters"]["filters"]["price"] == {"option": "exalted", "max": 3}
        assert asyncio.run(ptq.generate_pob_trade_link(build, "Weapon 2"))["error"] == "empty_slot"
    finally:
        engine.shutdown()


def test_parse_stat_weights_list_drops_zero_and_invalid_weights():
    out = ptq.parse_stat_weights(
        [
            {"stat": "dps", "weightMult": 1},
            {"stat": "ehp", "weightMult": 0},
            {"stat": "life", "weightMult": -2},
            {"stat": "mana", "weightMult": "abc"},
            {"stat": "spirit"},
        ]
    )
    assert out == [
        {"stat": "CombinedDPS", "weightMult": 1.0},
        {"stat": "Mana", "weightMult": 1.0},
        {"stat": "Spirit", "weightMult": 1.0},
    ]
    assert ptq.parse_stat_weights("TotalDPS:inf,TotalEHP:0.5") == [{"stat": "TotalEHP", "weightMult": 0.5}]


def test_resolve_pob_slot_offhand_aliases():
    assert ptq.resolve_pob_slot("weapon 2") == "Weapon 2"
    assert ptq.resolve_pob_slot("Off Hand") == "Weapon 2"
    assert ptq.resolve_pob_slot("shield") == "Weapon 2"


def test_pob_trade_url_roundtrip_and_weight_parsing():
    import base64
    import gzip
    import json

    from app.pob_trade_query import parse_stat_weights, resolve_pob_slot
    from app.tools.trade import encode_pob_trade_url

    assert resolve_pob_slot("leftRing") == "Ring 1"
    assert resolve_pob_slot("chest") == "Body Armour"
    assert resolve_pob_slot("crossbow") == "Weapon 1"
    assert parse_stat_weights("HitDPS:1.0,EHP:0.4") == [
        {"stat": "TotalDPS", "weightMult": 1.0},
        {"stat": "TotalEHP", "weightMult": 0.4},
    ]

    sample = {"status": {"option": "securable"}, "stats": [{"type": "weight", "value": {"min": 348.18}, "filters": []}]}
    url = encode_pob_trade_url("Conquerors of Wraeclast", sample)
    assert "/trade2/search/poe2/Conquerors%20of%20Wraeclast/H4sI" in url
    tok = url.rsplit("/", 1)[1]
    tok += "=" * ((4 - len(tok) % 4) % 4)
    decoded = json.loads(gzip.decompress(base64.urlsafe_b64decode(tok)))
    assert decoded == sample


def test_without_the_trade_sites_data_the_answer_says_so(pob2, monkeypatch):
    async def offline():
        raise ConnectionError("All connection attempts failed")

    monkeypatch.setattr(ptq, "load_trade_data", offline)
    link = _link()
    assert link["ok"] is False and link["error"] == "trade_data_unavailable" and "pathofexile.com" in link["message"]
