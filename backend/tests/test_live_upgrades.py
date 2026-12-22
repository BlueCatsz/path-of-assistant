"""Tests for RateGuard safety, auto Spirit/Res constraints, twin stat grouping, and 1-item PoB2 URLs."""

from __future__ import annotations

import asyncio
import base64
import gzip
import json
from typing import Any

import pytest

from app import live_listings, live_upgrades, pob_trade_query
from app.build_limits import attribute_breaks
from app.tools import trade, trade_price


def _decode_pob_url(url: str) -> dict[str, Any]:
    tok = url.rsplit("/", 1)[1]
    tok += "=" * ((4 - len(tok) % 4) % 4)
    return json.loads(gzip.decompress(base64.urlsafe_b64decode(tok)))


def _fake_stats_data() -> list[dict[str, Any]]:
    return [
        {
            "id": "explicit",
            "label": "Explicit",
            "entries": [
                {"id": "explicit.stat_3981240776", "text": "# to Spirit", "type": "explicit"},
                {"id": "explicit.stat_2704225257", "text": "# to Spirit", "type": "explicit"},
                {"id": "explicit.stat_1671376347", "text": "#% to Lightning Resistance", "type": "explicit"},
            ],
        },
        {
            "id": "pseudo",
            "label": "Pseudo",
            "entries": [
                {
                    "id": "pseudo.pseudo_total_lightning_resistance",
                    "text": "+#% total to Lightning Resistance",
                    "type": "pseudo",
                },
                {
                    "id": "pseudo.pseudo_total_fire_resistance",
                    "text": "+#% total to Fire Resistance",
                    "type": "pseudo",
                },
            ],
        },
    ]


def test_compute_slot_constraints_enforces_spirit_and_res_floors():
    audit = {
        "base": {
            "Spirit": 200,
            "SpiritUnreserved": -20,
            "FireResist": 75,
            "ColdResist": 75,
            "LightningResist": 75,
        },
        "slots": [
            {
                "slot": "Amulet",
                "without": {
                    "Spirit": 155,
                    "SpiritUnreserved": -65,
                    "FireResist": 75,
                    "ColdResist": 75,
                    "LightningResist": 75,
                },
            },
            {
                "slot": "Body Armour",
                "without": {
                    "Spirit": 155,
                    "SpiritUnreserved": -65,
                    "FireResist": 75,
                    "ColdResist": 75,
                    "LightningResist": 51,
                },
            },
        ],
    }

    amulet_c = pob_trade_query.compute_slot_constraints(audit, "Amulet")
    assert amulet_c == [
        {
            "text": "+45 to Spirit",
            "stat_type": None,
            "min": 45,
            "reason": "Keep current Spirit (+45)",
        }
    ]

    body_c = pob_trade_query.compute_slot_constraints(audit, "Body Armour")
    assert len(body_c) == 2
    assert body_c[0]["text"] == "+45 to Spirit"
    assert body_c[1] == {
        "text": "+24% to Lightning Resistance",
        "stat_type": "pseudo",
        "min": 24,
        "reason": "Keep Lightning Res capped (drops to 51% without slot)",
    }


def test_resolve_required_stats_groups_twin_ids_as_count_not_and():
    stats_data = _fake_stats_data()
    req_mods, count_groups, applied = pob_trade_query._resolve_required_stats(
        [
            {"text": "+45 to Spirit", "stat_type": None, "min": 45, "reason": "Keep current Spirit (+45)"},
            {
                "text": "+24% to Lightning Resistance",
                "stat_type": "pseudo",
                "min": 24,
                "reason": "Keep Lightning Res capped",
            },
        ],
        stats_data,
    )
    assert req_mods == [{"tradeId": "pseudo.pseudo_total_lightning_resistance", "value": 24}]
    assert count_groups == [
        {
            "type": "count",
            "value": {"min": 1},
            "filters": [
                {"id": "explicit.stat_3981240776", "value": {"min": 45}},
                {"id": "explicit.stat_2704225257", "value": {"min": 45}},
            ],
        }
    ]
    assert applied == ["Keep current Spirit (+45)", "Keep Lightning Res capped"]


def test_direct_item_url_pins_the_one_listing_without_a_weighted_sum():
    base_query = {
        "status": {"option": "securable"},
        "stats": [{"type": "weight", "value": {"min": 28.4}, "filters": [{"id": "explicit.stat_1", "value": {"weight": 2.0}}]}],
        "filters": {"type_filters": {"filters": {"category": {"option": "accessory.amulet"}}}},
    }
    entry = {
        "item": {
            "name": "Sol Torc", "typeLine": "Gold Amulet", "baseType": "Gold Amulet",
            "explicitMods": [
                {"description": "Adds 3 to 7 [Fire] Damage to Attacks", "hash": "stat.explicit.stat_adds"},
                {"description": "+31% to [Resistances|Cold Resistance]", "hash": "stat.explicit.stat_cold"},
                {"description": "+93 to maximum Life", "hash": "stat.explicit.stat_life"},
                {"description": "+20 to maximum Life", "hash": "stat.explicit.stat_life"},
                {"description": "10% reduced Attribute Requirements", "hash": "stat.explicit.stat_req"},
                "+5 to Strength",
            ],
        },
        "listing": {
            "account": {"name": "TestSeller"},
            "price": {"amount": 7, "currency": "divine"},
            "weight": 172.3,
        },
    }
    url = live_listings.direct_item_url("Conquerors of Wraeclast", entry, base_query)
    assert "/trade2/search/poe2/Conquerors%20of%20Wraeclast/H4sI" in url
    decoded = _decode_pob_url(url)
    # Only mods whose searched value is plainly the number shown
    exact = {"id": "explicit.stat_cold", "value": {"min": 31.0, "max": 31.0}}
    assert decoded["stats"] == [{"type": "and", "filters": [exact]}]
    assert decoded["type"] == "Gold Amulet"
    assert decoded["filters"]["trade_filters"]["filters"]["account"] == {"input": "TestSeller"}
    assert decoded["filters"]["trade_filters"]["filters"]["price"] == {"min": 7.0, "max": 7.0, "option": "divine"}
    # Original query must not be mutated
    assert base_query["stats"][0]["value"] == {"min": 28.4}


def test_find_best_live_upgrades_uses_shared_lock_fetches_20_and_ranks_safely(monkeypatch):
    fetched_batches: list[int] = []
    saved_calls = 0

    class FakeGuard:
        state_path = None

        def __init__(self):
            self.checks = 0

        def load(self):
            pass

        def save(self):
            nonlocal saved_calls
            saved_calls += 1
            return True

        def wait_needed(self, _policy: str, _count: int = 1) -> float:
            return 0.0

        def record_check(self):
            self.checks += 1

    fake_guard = FakeGuard()
    monkeypatch.setattr(trade_price, "GUARD", fake_guard)
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)

    fake_audit = {
        "dps_stat": "CombinedDPS",
        "base": {
            "CombinedDPS": 12000,
            "TotalEHP": 30000,
            "FireResist": 75,
            "ColdResist": 75,
            "LightningResist": 75,
            "Spirit": 200,
            "SpiritUnreserved": -20,
            "Str": 110,
            "Dex": 115,
            "Int": 80,
            "ReqStr": 100,
            "ReqDex": 110,
            "ReqInt": 75,
        },
        "slots": [
            {
                "slot": "Amulet",
                "name": "Old Amulet",
                "type": "Amulet",
                "without": {
                    "Spirit": 155,
                    "SpiritUnreserved": -65,
                    "FireResist": 75,
                    "ColdResist": 75,
                    "LightningResist": 75,
                },
                "mods": [],
            }
        ],
    }

    monkeypatch.setattr(live_upgrades.pob_engine, "audit_items", lambda _xml: fake_audit)
    monkeypatch.setattr(live_upgrades, "find_upgrades", lambda *_a, **_k: [])

    async def fake_generate(*_a, **_k):
        return {
            "ok": True,
            "league": "Conquerors of Wraeclast",
            "min_weight": 30.0,
            "applied_constraints": ["Keep current Spirit (+45)"],
            "url": trade.encode_pob_trade_url("Conquerors of Wraeclast", {"stats": []}),
            "query": {
                "query": {
                    "status": {"option": "securable"},
                    "stats": [{"type": "weight", "value": {"min": 30.0}, "filters": []}],
                    "filters": {"type_filters": {"filters": {"category": {"option": "accessory.amulet"}}}},
                },
                "sort": {"statgroup.0": "desc"},
            },
        }

    monkeypatch.setattr(live_upgrades, "generate_pob_trade_link", fake_generate)

    # Return 20 IDs (2 PoB2 fetch pages)
    async def fake_request(_guard, policy, _send, _link):
        if policy == "search":
            return {"id": "qid", "result": [f"id_{i}" for i in range(20)]}, None
        url = _send.args[0]  # capture f_url batch count
        batch_part = url.split("/fetch/", 1)[1].split("?", 1)[0]
        ids = [x for x in batch_part.split(",") if x]
        fetched_batches.append(len(ids))
        results = []
        for idx_str in ids:
            i = int(idx_str.split("_")[1])
            results.append(
                {
                    "item": {
                        "frameType": 2,
                        "name": f"Item {i}",
                        "typeLine": "Gold Amulet",
                        "explicitMods": [f"+{45 + i} to Spirit"],
                    },
                    "listing": {
                        "account": {"name": f"seller_{i}"},
                        "price": {"amount": 4 if i == 1 else 8, "currency": "divine"},
                        "weight": 100 + i,
                        "whisper": f"@seller_{i} hi",
                    },
                }
            )
        return {"result": results}, None

    monkeypatch.setattr(trade_price, "_request", fake_request)

    def fake_compare(xml, text: str):
        return {"base": fake_audit["base"], **fake_slots(xml, text)}

    def fake_slots(_xml, text: str):
        # Item 0 has highest raw DPS but breaks Spirit; Item 1 is safe and cheap (best gain/div).
        if "Item 0" in text:
            return {
                "slots": [
                    {
                        "slot": "Amulet",
                        "stats": {**fake_audit["base"], "CombinedDPS": 16000, "SpiritUnreserved": -40},
                    }
                ]
            }
        if "Item 1" in text:
            return {
                "slots": [
                    {
                        "slot": "Amulet",
                        "stats": {**fake_audit["base"], "CombinedDPS": 14000, "SpiritUnreserved": -10},
                    }
                ]
            }
        return {
            "slots": [
                {
                    "slot": "Amulet",
                    "stats": {**fake_audit["base"], "CombinedDPS": 12500, "SpiritUnreserved": -20},
                }
            ]
        }

    monkeypatch.setattr(live_upgrades.pob_engine, "compare_item", fake_compare)

    res = asyncio.run(
        live_upgrades.find_best_live_upgrades(
            "<PathOfBuilding2/>",
            total_budget=22,
            currency="divine",
            slot="Amulet",
        )
    )
    assert fetched_batches == [10, 10]
    assert saved_calls >= 1
    assert res["evaluated_count"] == 20
    assert res["budget_plan"]["per_slot_cap"] == 8.8
    assert res["applied_constraints"] == ["Keep current Spirit (+45)"]
    assert res["winner"]["name"] == "Item 1 Gold Amulet"
    assert res["winner"]["has_break"] is False
    assert res["winner"]["helps_spirit_deficit"] is True
    assert "log in" in res["sort_hint"].lower()
    assert res["live_search_url"] == "https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast/qid"
    assert "/H4sI" in res["winner"]["direct_trade_url"]
    decoded = _decode_pob_url(res["winner"]["direct_trade_url"])
    assert decoded["filters"]["trade_filters"]["filters"]["account"] == {"input": "seller_1"}
    # A weighted sum would need a trade-site login; these fake listings carry no stat ids
    assert decoded["stats"] == []


def test_find_best_empty_returns_strict_option_c_retry_options(monkeypatch):
    class FakeGuard:
        state_path = None
        def load(self): pass
        def save(self): return True
        def wait_needed(self, _p, _c=1): return 0.0
        def record_check(self): pass

    monkeypatch.setattr(trade_price, "GUARD", FakeGuard())
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    monkeypatch.setattr(live_upgrades.pob_engine, "audit_items", lambda _x: {"dps_stat": "CombinedDPS", "base": {}, "slots": []})
    monkeypatch.setattr(live_upgrades, "find_upgrades", lambda *_a, **_k: [])

    async def fake_generate(*_a, **_k):
        return {
            "ok": True,
            "league": "Conquerors of Wraeclast",
            "min_weight": 50.0,
            "applied_constraints": ["Keep current Spirit (+45)"],
            "url": trade.encode_pob_trade_url("Conquerors of Wraeclast", {"stats": []}),
            "query": {"query": {"status": {"option": "securable"}, "stats": [{"type": "weight", "value": {"min": 50.0}, "filters": []}]}},
        }

    async def fake_request(_guard, _policy, _send, _link):
        return {"id": "empty_q", "result": []}, None

    monkeypatch.setattr(live_upgrades, "generate_pob_trade_link", fake_generate)
    monkeypatch.setattr(trade_price, "_request", fake_request)

    res = asyncio.run(
        live_upgrades.find_best_live_upgrades(
            "<PathOfBuilding2/>",
            total_budget=22,
            currency="divine",
            slot="Amulet",
        )
    )
    assert res["winner"] is None
    assert res["empty_reason"] == "no_instant_buyout_matches"
    assert res["instant_buyout_only"] is True
    actions = [o["action"] for o in res["retry_options"]]
    assert actions == ["include_whispers", "relax_weights"]


def test_find_best_filters_downgrades_and_flags_marginal_overpriced(monkeypatch):
    class FakeGuard:
        state_path = None
        def load(self): pass
        def save(self): return True
        def wait_needed(self, _p, _c=1): return 0.0
        def record_check(self): pass

    base_stats = {"CombinedDPS": 10000, "TotalEHP": 20000, "FireResist": 75, "ColdResist": 75, "LightningResist": 75, "Spirit": 200, "SpiritUnreserved": 0}
    monkeypatch.setattr(trade_price, "GUARD", FakeGuard())
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    monkeypatch.setattr(live_upgrades.pob_engine, "audit_items", lambda _x: {"dps_stat": "CombinedDPS", "base": base_stats, "slots": []})
    monkeypatch.setattr(live_upgrades, "find_upgrades", lambda *_a, **_k: [])

    async def fake_generate(*_a, **_k):
        return {
            "ok": True,
            "league": "Conquerors of Wraeclast",
            "min_weight": 40.0,
            "applied_constraints": [],
            "url": trade.encode_pob_trade_url("Conquerors of Wraeclast", {"stats": []}),
            "query": {"query": {"status": {"option": "securable"}, "stats": [{"type": "weight", "value": {"min": 40.0}, "filters": []}]}},
        }

    async def fake_request(_guard, policy, _send, _link):
        if policy == "search":
            return {"id": "q1", "result": ["id_down", "id_tiny"]}, None
        return {
            "result": [
                {"item": {"frameType": 2, "name": "Downgrade", "typeLine": "Gold Amulet"}, "listing": {"account": {"name": "a"}, "price": {"amount": 2, "currency": "divine"}, "weight": 40}},
                {"item": {"frameType": 2, "name": "TinyExpensive", "typeLine": "Gold Amulet"}, "listing": {"account": {"name": "b"}, "price": {"amount": 8, "currency": "divine"}, "weight": 41}},
            ]
        }, None

    def fake_compare(xml, text: str):
        return {"base": base_stats, **fake_slots(xml, text)}

    def fake_slots(_xml, text: str):
        if "Downgrade" in text:
            return {"slots": [{"slot": "Amulet", "stats": {**base_stats, "CombinedDPS": 9500}}]}
        return {"slots": [{"slot": "Amulet", "stats": {**base_stats, "CombinedDPS": 10150, "TotalEHP": 20200}}]}

    monkeypatch.setattr(live_upgrades, "generate_pob_trade_link", fake_generate)
    monkeypatch.setattr(trade_price, "_request", fake_request)
    monkeypatch.setattr(live_upgrades.pob_engine, "compare_item", fake_compare)

    res = asyncio.run(
        live_upgrades.find_best_live_upgrades(
            "<PathOfBuilding2/>",
            total_budget=22,
            currency="divine",
            slot="Amulet",
        )
    )
    assert res["evaluated_count"] == 2
    assert res["winner"]["name"] == "TinyExpensive Gold Amulet"
    assert res["runner_ups"] == []  # downgrade excluded
    assert res["winner"]["marginal_warning"] is not None
    assert "too expensive" in res["winner"]["marginal_warning"]


def test_trim_query_complexity_preserves_constraints_and_top_weights():
    qt = {
        "status": {"option": "securable"},
        "stats": [
            {
                "type": "weight",
                "value": {"min": 10.0},
                "filters": [{"id": f"explicit.stat_{i}", "value": {"weight": float(i)}} for i in range(1, 33)],
            },
            {"type": "and", "filters": [{"id": "pseudo.pseudo_total_cold_resistance", "value": {"min": 21}}]},
            {"type": "not", "filters": []},
            {
                "type": "count",
                "value": {"min": 1},
                "filters": [
                    {"id": "explicit.stat_3981240776", "value": {"min": 45}},
                    {"id": "explicit.stat_2704225257", "value": {"min": 45}},
                ],
            },
        ],
    }
    trimmed = pob_trade_query._trim_query_complexity(qt, max_total_filters=16)
    types = [g["type"] for g in trimmed["stats"]]
    assert "not" not in types  # empty group removed
    assert "and" in types and "count" in types  # Spirit & Res preserved
    weight_filters = trimmed["stats"][0]["filters"]
    assert len(weight_filters) == 13  # 16 - 1 (res) - 2 (spirit twin IDs)
    assert weight_filters[0]["value"]["weight"] == 32.0
    assert weight_filters[-1]["value"]["weight"] == 20.0
    assert len(qt["stats"][0]["filters"]) == 32  # original untouched


# --- live search: what the trade site really accepts and sends (checked 2026-12-22) ---

WEIGHTED = {
    "status": {"option": "securable"},
    "stats": [
        {
            "type": "weight",
            "value": {"min": 60},
            "filters": [
                {"id": "explicit.minion_level", "value": {"weight": 100}},
                {"id": "explicit.lightning", "value": {"weight": 2}},
                {"id": "explicit.tiny", "value": {"weight": 0.01}},
                {"id": "explicit.spirit", "value": {"weight": 5}},
                {"id": "enchant.unknown_roll", "value": {"weight": 50}},
            ],
        },
        {"type": "not", "filters": []},
        {"type": "and", "filters": [{"id": "explicit.spirit", "value": {"min": 40}}]},
    ],
    "filters": {"type_filters": {"filters": {"category": {"option": "accessory.belt"}}}},
}
ROLLS = {"explicit.minion_level": 1.0, "explicit.lightning": 31.0, "explicit.tiny": 10.0, "explicit.spirit": 30.0}


def test_live_search_never_sends_a_weighted_sum():
    mods = live_upgrades._live_mod_filters(WEIGHTED, ROLLS)
    # Best first; no mod that barely helps, is required already or has no known roll
    assert mods == [
        {"id": "explicit.minion_level", "value": {"min": 1.0}},
        {"id": "explicit.lightning", "value": {"min": 31.0}},
    ]
    body = live_upgrades._live_search_body(WEIGHTED, mods, 2)
    assert body["sort"] == {"price": "asc"}
    assert [g["type"] for g in body["query"]["stats"]] == ["count", "and"]
    assert body["query"]["stats"][0]["value"] == {"min": 2}
    assert WEIGHTED["stats"][0]["type"] == "weight"  # the player's own link keeps the weighted sum


def test_live_search_relaxes_the_rolls_and_stays_small():
    relaxed = live_upgrades._live_mod_filters(WEIGHTED, ROLLS, relax=0.9)
    assert relaxed[1]["value"] == {"min": 27.9}
    many = {"stats": [{"type": "weight", "filters": [{"id": f"s{i}", "value": {"weight": 10}} for i in range(30)]}]}
    assert len(live_upgrades._live_mod_filters(many, {f"s{i}": 5.0 for i in range(30)})) == live_upgrades.LIVE_MAX_FILTERS
    # An empty slot has no tiers to read rolls from: the biggest weights at any roll
    assert live_upgrades._live_mod_filters(WEIGHTED, {})[0] == {"id": "explicit.minion_level"}
    assert live_upgrades._live_searches(9) == [(3, "asc"), (2, "asc")]
    assert live_upgrades._live_searches(3) == [(2, "asc"), (1, "asc")]
    assert live_upgrades._live_searches(1) == [(1, "asc")]
    assert live_upgrades._live_searches(0) == [(0, "asc")]


def test_listing_mods_sent_as_objects_become_plain_item_text():
    entry = {
        "item": {
            "rarity": "Rare",
            "name": "Horror Twine",
            "typeLine": "Rawhide Belt",
            "baseType": "Rawhide Belt",
            "ilvl": 79,
            "properties": [{"name": "[Quality]", "values": [["+20%", 1]]}],
            "implicitMods": [{"description": "Has 2 [Charm] Slots", "domain": "implicit"}],
            "explicitMods": [
                {"description": "+30% to [Resistances|Fire Resistance]", "domain": "explicit"},
                "+93 to maximum Life",
            ],
        }
    }
    text = live_listings.listing_to_item_text(entry)
    assert text.splitlines()[:3] == ["Rarity: RARE", "Horror Twine", "Rawhide Belt"]
    assert "Quality: +20%" in text
    assert "Has 2 Charm Slots (implicit)" in text
    assert "+30% to Fire Resistance" in text
    assert "+93 to maximum Life" in text
    assert "[" not in text and "{" not in text
    assert live_listings._listing_mods(entry["item"]) == [
        "Has 2 Charm Slots", "+30% to Fire Resistance", "+93 to maximum Life",
    ]


def _live_lookup(monkeypatch, request, *, wait=lambda policy: 0.0):
    class FakeGuard:
        state_path = None
        def load(self): pass
        def save(self): return True
        def wait_needed(self, policy, _c=1): return wait(policy)
        def record_check(self): pass

    base = {"MinionDPS": 1000, "TotalEHP": 20000}
    monkeypatch.setattr(trade_price, "GUARD", FakeGuard())
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    audit = {"dps_stat": "MinionDPS", "level": 80, "base": base, "slots": []}
    monkeypatch.setattr(live_upgrades.pob_engine, "audit_items", lambda _x: audit)
    monkeypatch.setattr(live_upgrades, "find_upgrades", lambda *_a, **_k: [])

    async def fake_rolls(*_a, **_k):
        return {f"s{i}": 5.0 for i in range(9)}

    async def fake_generate(*_a, **kwargs):
        assert kwargs["weights"] == "TotalDPS:1.0,TotalEHP:1.0"  # what ``score`` ranks by
        query = {"status": {"option": "securable"}, "stats": [
            {"type": "weight", "filters": [{"id": f"s{i}", "value": {"weight": 10}} for i in range(9)]}
        ]}
        return {"ok": True, "league": "L", "url": "https://weighted", "query": {"query": query}}

    monkeypatch.setattr(live_upgrades, "_typical_rolls", fake_rolls)
    monkeypatch.setattr(live_upgrades, "generate_pob_trade_link", fake_generate)
    monkeypatch.setattr(trade_price, "_request", request)
    monkeypatch.setattr(live_upgrades.pob_engine, "compare_item", lambda _x, _t: {
        "base": base, "slots": [
            {"slot": "Ring 1", "stats": {**base, "MinionDPS": 9000}},
            {"slot": "Ring 2", "stats": {**base, "MinionDPS": 1100}},
        ],
    })
    return asyncio.run(live_upgrades.find_best_live_upgrades("<PathOfBuilding2/>", total_budget=20, slot="Ring 2"))


def test_live_lookup_mixes_cheap_and_dear_listings_and_reads_only_its_own_slot(monkeypatch):
    sent, fetched = [], []

    async def request(_guard, policy, send, _link):
        if policy == "search":
            body = send.keywords["json"]
            sent.append((body["query"]["stats"][0]["value"]["min"], body["sort"]["price"]))
            ids = [f"{body['sort']['price']}{i}" for i in range(100)]
            return {"id": f"q{len(sent)}", "result": ids}, None
        fetched.append(send.args[0].split("/fetch/", 1)[1])
        ids = fetched[-1].split("?", 1)[0].split(",")
        return {"result": [
            {"item": {"baseType": "Gold Ring", "typeLine": "Gold Ring"},
             "listing": {"price": {"amount": 1, "currency": "divine"}}} for _ in ids
        ]}, None

    res = _live_lookup(monkeypatch, request)
    assert sent == [(3, "asc"), (3, "desc")]
    assert [f.split("?", 1)[0].split(",")[0] for f in fetched] == ["asc0", "desc0"]
    assert ["q1" in fetched[0], "q2" in fetched[1]] == [True, True]  # a listing is read through its own search
    assert res["evaluated_count"] == 20
    assert res["dps_stat"] == "MinionDPS"
    assert res["winner"]["dps_pct"] == 10.0  # Ring 2, not the +800% of the other ring slot


def test_live_lookup_asks_for_less_when_the_site_says_too_complex(monkeypatch):
    sizes = []

    async def request(_guard, policy, send, _link):
        if policy != "search":
            return {"result": []}, None
        sizes.append(len(send.keywords["json"]["query"]["stats"][0]["filters"]))
        if sizes[-1] > 6:
            return None, {"error": "trade_http_error", "status": 400, "detail": "Query is too complex.", "message": "no"}
        return {"id": "q", "result": []}, None

    res = _live_lookup(monkeypatch, request)
    assert sizes == [9, 6, 6]
    assert "error" not in res

    async def always_refused(_guard, _policy, _send, _link):
        sizes.append(0)
        return None, {"error": "trade_http_error", "status": 400, "detail": "Query is too complex.", "message": "no"}

    sizes.clear()
    res = _live_lookup(monkeypatch, always_refused)
    assert res["error"] == "trade_http_error" and res["weighted_trade_url"] == "https://weighted"
    assert len(sizes) == 3  # 9, 6 and 3 mods, then it gives up


def test_slot_floors_keep_skill_levels_and_skip_ignored_resistance():
    audit = {
        "dps_stat": "MinionDPS",
        "base": {"MinionDPS": 100, "LightningResist": 75, "IgnoredResists": []},
        "slots": [
            # The item shows +4 with its catalyst; the floor is the roll a listing can have
            {"slot": "Amulet", "explicits": ["+4 to Level of all Minion Skills", "+40 to maximum Life"],
             "skill_levels": ["+3 to Level of all Minion Skills"],
             "without": {"MinionDPS": 60, "LightningResist": 40, "IgnoredResists": ["LightningResist"]}},
            {"slot": "Gloves", "skill_levels": ["+2 to Level of all Melee Skills"],
             "without": {"MinionDPS": 100, "LightningResist": 75}},
        ],
    }
    assert [(c["text"], c["min"]) for c in pob_trade_query.compute_slot_constraints(audit, "Amulet")] == [
        ("+3 to Level of all Minion Skills", 3)
    ]
    # Levels that do nothing for this build are not worth protecting
    assert pob_trade_query.compute_slot_constraints(audit, "Gloves") == []


def test_typical_rolls_come_from_tiers_the_character_can_wear(monkeypatch):
    async def fake_data():
        return {"items": [], "stats": [{"id": "explicit", "label": "Explicit", "entries": [
            {"id": "explicit.life", "text": "# to maximum Life", "type": "explicit"},
        ]}]}

    monkeypatch.setattr(live_upgrades, "load_trade_data", fake_data)

    def life(level, low, high):
        return {"id": f"Life{level}", "type": "Prefix", "affix": "", "level": level, "group": "Life",
                "lines": [f"+({low}-{high}) to maximum Life"]}

    tiers = [life(1, 10, 19), life(20, 30, 39), life(40, 50, 59), life(60, 70, 79), life(90, 100, 120)]
    audit = {"level": 65, "slots": [{"slot": "Belt", "type": "Belt", "mods": tiers}]}
    # Two tiers under the best one a level 65 character can wear, at its lowest roll
    assert asyncio.run(live_upgrades._typical_rolls(audit, "Belt", None)) == {"explicit.life": 30.0}
    assert asyncio.run(live_upgrades._typical_rolls(audit, "Ring 1", None)) == {}


def test_live_lookup_widens_the_search_and_never_calls_a_paused_one_empty(monkeypatch):
    sent = []

    async def request(_guard, policy, send, _link):
        if policy != "search":
            return {"result": []}, None
        sent.append(send.keywords["json"]["query"]["stats"][0]["value"]["min"])
        return {"id": f"q{len(sent)}", "result": []}, None

    res = _live_lookup(monkeypatch, request)
    assert sent == [3, 2]
    assert res["empty_reason"] == "no_instant_buyout_matches"

    # The guard closes after the first search: the wider one was never sent
    sent.clear()
    res = _live_lookup(monkeypatch, request, wait=lambda policy: 7.0 if sent and policy == "search" else 0.0)
    assert sent == [3]
    assert res["error"] == "rate_limited" and res["retry_after_seconds"] == 7
    assert "empty_reason" not in res


def test_one_lookup_fits_in_the_rate_guards_share():
    assert trade_price.budget(5) >= live_upgrades._LIVE_SEARCHES


# --- which listing wins, and what happens when a lookup cannot answer ---

BELT_BASE = {
    "CombinedDPS": 10000, "TotalEHP": 20000, "FireResist": 75, "ColdResist": 75, "LightningResist": 75,
    "Str": 50, "ReqStr": 50,
}


def _belt_lookup(monkeypatch, listings, *, audit=None, slot="Belt", guard=None, compare=None):
    """A lookup over ``listings``: {name: (amount, currency, stats after the swap)}."""
    class FakeGuard:
        state_path = None
        def load(self): pass
        def save(self): return True
        def wait_needed(self, _policy, _count=1): return 0.0
        def record_check(self): pass

    monkeypatch.setattr(trade_price, "GUARD", guard or FakeGuard())
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    monkeypatch.setattr(
        live_upgrades.pob_engine, "audit_items",
        lambda _x: audit or {"dps_stat": "CombinedDPS", "base": BELT_BASE, "slots": []},
    )
    monkeypatch.setattr(live_upgrades, "find_upgrades", lambda *_a, **_k: [])

    async def fake_generate(*_a, **_k):
        return {"ok": True, "league": "L", "url": "https://weighted", "query": {"query": {"stats": []}}}

    async def request(_guard, policy, _send, _link):
        if policy == "search":
            return {"id": "q", "result": list(listings)}, None
        return {"result": [
            {"item": {"name": name, "typeLine": "Rawhide Belt", "baseType": "Rawhide Belt"},
             "listing": {"price": {"amount": amount, "currency": currency}}}
            for name, (amount, currency, _after) in listings.items()
        ]}, None

    def by_name(_xml, text):
        after = next(after for name, (_a, _c, after) in listings.items() if name in text)
        return {"base": BELT_BASE, "slots": [{"slot": "Belt", "stats": {**BELT_BASE, **after}}]}

    monkeypatch.setattr(live_upgrades, "generate_pob_trade_link", fake_generate)
    monkeypatch.setattr(trade_price, "_request", request)
    monkeypatch.setattr(live_upgrades.pob_engine, "compare_item", compare or by_name)
    return asyncio.run(live_upgrades.find_best_live_upgrades("<PathOfBuilding2/>", total_budget=20, slot=slot))


def test_nearly_free_trifles_never_hide_the_real_upgrade(monkeypatch):
    trifles = {f"Trifle{i}": (0.05 + i / 100, "divine", {"CombinedDPS": 10050 + i}) for i in range(5)}
    res = _belt_lookup(monkeypatch, {
        **trifles,
        "Strong": (4, "divine", {"CombinedDPS": 11000}),
        "Dearer": (7, "divine", {"CombinedDPS": 11020}),
        "Bargain": (0.5, "divine", {"CombinedDPS": 10500}),
    })
    # +10.2% for 7 div is as good as +10% for 4 div: the cheaper one wins
    assert res["winner"]["name"].startswith("Strong")
    assert res["runner_ups"][0]["name"].startswith("Bargain") and res["runner_ups"][0]["best_value"] is True
    assert res["runner_ups"][1]["name"].startswith("Dearer")


def test_only_trifles_found_are_still_shown_as_small(monkeypatch):
    res = _belt_lookup(monkeypatch, {"Trifle": (0.1, "divine", {"CombinedDPS": 10080})})
    assert res["winner"]["name"].startswith("Trifle")
    assert res["winner"]["marginal_warning"] == "Only a small upgrade."


def test_an_item_that_breaks_something_is_never_the_winner(monkeypatch):
    broken = {
        "NoRes": (1, "divine", {"CombinedDPS": 13000, "LightningResist": 70}),
        "NoStr": (1, "divine", {"CombinedDPS": 12000, "Str": 30}),
    }
    res = _belt_lookup(monkeypatch, broken)
    assert res["winner"] is None and "no winner" in res["message"]
    assert [bool(r["res_cap_breaks"]) for r in res["runner_ups"]] == [True, False]
    assert res["runner_ups"][1]["attr_breaks"] == ["Needs 50 Strength, the character has 30."]

    res = _belt_lookup(monkeypatch, {**broken, "Clean": (1, "divine", {"CombinedDPS": 10500})})
    assert res["winner"]["name"].startswith("Clean")
    assert all(r["has_break"] for r in res["runner_ups"])


def test_a_shortage_the_build_already_has_does_not_rule_out_every_item():
    short = {"Dex": 40, "ReqDex": 60}
    assert attribute_breaks(short, short) == []
    assert attribute_breaks(short, {"Dex": 45, "ReqDex": 60}) == []
    assert attribute_breaks(short, {"Dex": 35, "ReqDex": 60}) == ["Needs 60 Dexterity, the character has 35."]


def test_a_price_without_an_exchange_rate_still_competes_by_its_gain(monkeypatch):
    listings = {
        "ExPriced": (30, "exalted", {"CombinedDPS": 10800}),
        "DivPriced": (3, "divine", {"CombinedDPS": 10400}),
    }
    rates = live_upgrades.exchange_rates
    monkeypatch.setattr(rates, "_per_divine", {"divine": 1.0, "exalted": 300.0})
    leagues = []

    async def load(league):
        leagues.append(league)
        return len(leagues) > 1

    monkeypatch.setattr(rates, "load", load)
    # Another league's rates are still in memory, but this league's could not be read
    winner = _belt_lookup(monkeypatch, listings)["winner"]
    assert winner["name"].startswith("ExPriced") and winner["gain_per_unit"] is None
    assert winner["price_in_budget_currency"] is None
    assert _belt_lookup(monkeypatch, listings)["winner"]["price_in_budget_currency"] == 0.1
    assert leagues == ["L", "L"]
    _belt_lookup(monkeypatch, {"DivPriced": listings["DivPriced"]})
    assert len(leagues) == 2  # every price is in the budget currency: no rates needed


def test_listings_pob2_cannot_compare_are_an_error_not_an_empty_market(monkeypatch):
    listings = {"Any": (1, "divine", {})}
    monkeypatch.setattr(live_upgrades.pob_engine, "last_error", "PoB2 could not read this item.")
    res = _belt_lookup(monkeypatch, listings, compare=lambda _x, _t: None)
    assert res["error"] == "comparison_failed" and "could not read this item" in res["message"]
    assert res["weighted_trade_url"] == "https://weighted"

    other_slot = {"base": BELT_BASE, "slots": [{"slot": "Ring 1", "stats": BELT_BASE}]}
    res = _belt_lookup(monkeypatch, listings, compare=lambda _x, _t: other_slot)
    assert res["error"] == "comparison_failed" and "no Belt slot" in res["message"]


def test_a_second_lookup_waits_out_the_short_rate_window(monkeypatch):
    now, slept = [1000.0], []

    async def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(live_upgrades.asyncio, "sleep", sleep)
    guard = trade_price.RateGuard(clock=lambda: now[0])
    for _ in range(2):
        guard.record_sent("search")
    now[0] += 4
    listings = {"Good": (1, "divine", {"CombinedDPS": 11000})}
    assert _belt_lookup(monkeypatch, listings, guard=guard)["winner"]
    assert [round(s) for s in slept] == [6]

    # A long block is reported at once
    slept.clear()
    guard.block(600)
    res = _belt_lookup(monkeypatch, listings, guard=guard)
    assert res["error"] == "rate_limited" and slept == []


def test_weapon_lookups_use_the_weapon_set_the_build_is_calculated_with(monkeypatch):
    def audit(*slots):
        return {"dps_stat": "CombinedDPS", "base": BELT_BASE, "slots": [{"slot": s} for s in slots]}

    name = pob_trade_query.slot_in_active_set
    assert name(audit("Belt", "Weapon 1 Swap"), "Weapon 1") == "Weapon 1 Swap"
    assert name(audit("Weapon 1 Swap"), "Weapon 2") == "Weapon 2 Swap"  # the empty off hand of the same set
    assert name(audit("Weapon 2 Set 3"), "Weapon 1") == "Weapon 1 Set 3"
    assert name(audit("Weapon 1"), "Weapon 1") == "Weapon 1"
    assert name(audit("Weapon 1 Swap"), "Belt") == "Belt"
    assert name(None, "Weapon 1") == "Weapon 1"

    after = {"slot": "Weapon 1 Swap", "stats": {**BELT_BASE, "CombinedDPS": 12000}}
    res = _belt_lookup(
        monkeypatch, {"Bow": (1, "divine", {})}, slot="bow", audit=audit("Weapon 1 Swap"),
        compare=lambda _x, _t: {"base": BELT_BASE, "slots": [after]},
    )
    assert res["winner"]["dps_pct"] == 20.0


def test_skill_levels_that_add_no_damage_are_not_required(monkeypatch):
    audit = {
        "dps_stat": "CombinedDPS",
        "base": {"CombinedDPS": 100},
        "slots": [{
            "slot": "Amulet", "without": {"CombinedDPS": 60},
            # +4 / +3: the shown line includes the catalyst's extra level
            "explicits": ["+4 to Level of all Minion Skills", "+2 to Level of all Spell Skills", "+30% to Critical Damage Bonus"],
            "skill_levels": ["+3 to Level of all Minion Skills", "+2 to Level of all Spell Skills"],
        }],
    }

    def try_mods(_xml, _slot, variants):
        return [{"CombinedDPS": 100 if any("Spell" in ln for ln in lines) else 80} for lines in variants]

    monkeypatch.setattr(live_upgrades.pob_engine, "try_mods", try_mods)
    idle = pob_trade_query._idle_skill_levels("<x/>", audit, "Amulet")
    assert idle == {"+3 to Level of all Minion Skills"}
    floors = pob_trade_query.compute_slot_constraints(audit, "Amulet", idle_levels=idle)
    assert [c["text"] for c in floors] == ["+2 to Level of all Spell Skills"]
    # PoB2 cannot tell: keep both
    monkeypatch.setattr(live_upgrades.pob_engine, "try_mods", lambda *_a: None)
    assert pob_trade_query._idle_skill_levels("<x/>", audit, "Amulet") == set()


def _patch_find_best(monkeypatch, listings: list[dict[str, Any]], compare):
    class FakeGuard:
        state_path = None
        def load(self): pass
        def save(self): return True
        def wait_needed(self, _p, _c=1): return 0.0
        def record_check(self): pass

    base_stats = {"CombinedDPS": 10000, "TotalEHP": 20000, "FireResist": 75, "ColdResist": 75, "LightningResist": 75}
    monkeypatch.setattr(trade_price, "GUARD", FakeGuard())
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    monkeypatch.setattr(live_upgrades.pob_engine, "audit_items", lambda _x: {"dps_stat": "CombinedDPS", "base": base_stats, "slots": []})
    monkeypatch.setattr(live_upgrades, "find_upgrades", lambda *_a, **_k: [])

    async def fake_generate(*_a, **_k):
        return {
            "ok": True,
            "league": "Standard",
            "min_weight": 40.0,
            "applied_constraints": [],
            "url": trade.encode_pob_trade_url("Standard", {"stats": []}),
            "query": {"query": {"status": {"option": "securable"}, "stats": [{"type": "weight", "value": {"min": 40.0}, "filters": []}]}},
        }

    async def fake_request(_guard, policy, _send, _link):
        if policy == "search":
            return {"id": "q1", "result": [f"id{i}" for i in range(len(listings))]}, None
        return {"result": listings}, None

    monkeypatch.setattr(live_upgrades, "generate_pob_trade_link", fake_generate)
    monkeypatch.setattr(trade_price, "_request", fake_request)
    monkeypatch.setattr(live_upgrades.pob_engine, "compare_item", lambda _x, text: compare(text, base_stats))


def test_find_best_ranks_listings_priced_in_other_currencies(monkeypatch):
    listings = [
        {"item": {"frameType": 2, "name": "ExPriced", "typeLine": "Gold Ring"}, "listing": {"account": {"name": "a"}, "price": {"amount": 100, "currency": "exalted"}}},
        {"item": {"frameType": 2, "name": "DivPriced", "typeLine": "Gold Ring"}, "listing": {"account": {"name": "b"}, "price": {"amount": 4, "currency": "divine"}}},
    ]

    def compare(_text, base):
        return {"base": base, "slots": [{"slot": "Ring 1", "stats": {**base, "CombinedDPS": 11000}}]}

    _patch_find_best(monkeypatch, listings, compare)

    async def loaded(_league):
        return True

    monkeypatch.setattr(live_upgrades.exchange_rates, "load", loaded)
    monkeypatch.setattr(live_upgrades.exchange_rates, "_per_divine", {"divine": 1.0, "exalted": 400.0})
    res = asyncio.run(live_upgrades.find_best_live_upgrades("<x/>", total_budget=20, slot="Ring 1"))
    # 100 ex == 0.25 div for the same gain beats 4 div; before, the ex listing had no value score at all.
    assert res["winner"]["name"] == "ExPriced Gold Ring"
    assert res["winner"]["price_in_budget_currency"] == 0.25
    assert res["winner"]["gain_per_unit"] is not None


def test_find_best_custom_cap_is_bounded_and_described(monkeypatch):
    listing = {"item": {"frameType": 2, "name": "B", "typeLine": "Belt"}, "listing": {"price": {"amount": 1, "currency": "divine"}}}
    _patch_find_best(
        monkeypatch,
        [listing],
        lambda _t, base: {"base": base, "slots": [{"slot": "Belt", "stats": {**base, "CombinedDPS": 10500}}]},
    )
    res = asyncio.run(live_upgrades.find_best_live_upgrades("<x/>", total_budget=10, max_per_item=50, slot="Belt"))
    assert res["budget_plan"]["per_slot_cap"] == 10
    res2 = asyncio.run(live_upgrades.find_best_live_upgrades("<x/>", total_budget=10, max_per_item=3, slot="Belt"))
    assert res2["budget_plan"]["per_slot_cap"] == 3
    assert "your max per item" in res2["budget_plan"]["note"]


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf")])
def test_find_best_rejects_invalid_budget(monkeypatch, bad):
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    res = asyncio.run(live_upgrades.find_best_live_upgrades("<x/>", total_budget=bad))
    assert res["error"] == "invalid_budget"


def test_upgrade_list_applies_the_budget_and_drops_unresolved_links(monkeypatch):
    from app import upgrade_links

    asked: list[dict] = []

    async def fake_link(spec: dict):
        asked.append(spec)
        broken = spec["category"] == "boots"
        return {"url": "https://www.pathofexile.com/trade2/search/poe2/x?q=1", "unresolved": ["bad stat"] if broken else []}

    found = [{"slot": slot, "trade_spec": {"category": slot, "stats": []}} for slot in ("helmet", "boots", "belt")]
    monkeypatch.setattr(upgrade_links.pob_engine, "audit_items", lambda _xml: {"slots": []})
    monkeypatch.setattr(upgrade_links, "find_upgrades", lambda *_a: [dict(up) for up in found])
    monkeypatch.setattr(upgrade_links, "build_trade_search_link", fake_link)

    out = asyncio.run(upgrade_links.upgrades_with_links("<x/>", max_price=50, limit=2))
    assert out == {
        "count": 2,
        "upgrades": [
            {"slot": "helmet", "trade_url": "https://www.pathofexile.com/trade2/search/poe2/x?q=1"},
            {"slot": "boots", "trade_url": None, "trade_unresolved": ["bad stat"]},
        ],
    }
    assert all(spec["max_price"] == 50 and spec["price_currency"] == "exalted" for spec in asked)

    asked.clear()
    asyncio.run(upgrade_links.upgrades_with_links("<x/>", limit=1))
    assert asked == [{"category": "helmet", "stats": []}]
    monkeypatch.setattr(upgrade_links.pob_engine, "audit_items", lambda _xml: None)
    assert "error" in asyncio.run(upgrade_links.upgrades_with_links("<x/>"))


def test_res_warnings_listing_text_and_the_live_search_switch(monkeypatch):
    from app import item_upgrades, live_listings, live_upgrades
    from app.tools import trade_price

    # 1. Resistance cap break warning flags Lightning dropping below 75%
    res_warns = item_upgrades.res_cap_warnings(
        {"FireResist": 80, "ColdResist": 75, "LightningResist": 75},
        {"FireResist": 75, "ColdResist": 75, "LightningResist": 69},
    )
    assert res_warns == ["Lightning Res drops below cap (75% -> 69%)"]

    # 2. Listing -> PoE 2 clipboard text
    text = live_listings.listing_to_item_text(
        {
            "item": {
                "frameType": 2,
                "name": "Storm Band",
                "typeLine": "Prismatic Ring",
                "ilvl": 82,
                "implicitMods": ["+10% to all Elemental Resistances"],
                "explicitMods": ["+78 to maximum Life", "+32% to Lightning Resistance"],
            }
        }
    )
    assert "Rarity: RARE" in text
    assert "Storm Band" in text
    assert "+78 to maximum Life" in text

    # 3. Opt-in gate blocks live search when Live price check is OFF
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: False)
    gated = asyncio.run(
        live_upgrades.find_best_live_upgrades("<PathOfBuilding2/>", total_budget=22, currency="divine")
    )
    assert gated["error"] == "price_check_disabled"


@pytest.mark.parametrize("command, function, expected", [
    (["pob-upgrades", "--limit", "2", "--max-price", "5", "--currency", "divine"], "upgrades_with_links",
     {"slot": None, "limit": 2, "max_price": 5.0, "currency": "divine"}),
    (["pob-find-best", "--total-budget", "22", "--slot", "leftRing", "--require-stat", "+45 to Spirit"], "find_best_live_upgrades",
     {"total_budget": 22.0, "currency": "divine", "slot": "leftRing", "required_stats": ["+45 to Spirit"], "auto_constraints": True}),
    (["pob-trade-query", "--slot", "Belt", "--include-offline", "--no-auto-constraints"], "generate_pob_trade_link",
     {"instant_buyout_only": False, "required_stats": None, "auto_constraints": False}),
])
def test_the_command_line_passes_its_options_on(monkeypatch, capsys, command, function, expected):
    from scripts import poe2_tool

    asked = {}

    async def answer(xml, *_slot, **options):
        asked.update(options, xml=xml)
        return {"ok": True, "query": {"many": "filters"}} if function == "generate_pob_trade_link" else {"ok": True}

    monkeypatch.setattr(poe2_tool, "stored_build_xml", lambda _id: ("<x/>", None))
    monkeypatch.setattr(poe2_tool, function, answer)
    monkeypatch.setattr(poe2_tool.pob_engine, "shutdown", lambda: None)
    monkeypatch.setattr("sys.argv", ["poe2_tool.py", command[0], "--id", "b", *command[1:]])
    poe2_tool.main()
    assert json.loads(capsys.readouterr().out) == {"ok": True}
    assert asked["xml"] == "<x/>" and {key: asked[key] for key in expected} == expected


def test_the_command_line_names_an_unknown_build(monkeypatch, capsys):
    from scripts import poe2_tool

    monkeypatch.setattr(poe2_tool.pob_engine, "shutdown", lambda: None)
    monkeypatch.setattr("sys.argv", ["poe2_tool.py", "pob-trade-query", "--id", "0" * 40, "--slot", "Belt"])
    poe2_tool.main()
    assert json.loads(capsys.readouterr().out).get("error")
