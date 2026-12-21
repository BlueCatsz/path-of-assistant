"""Tests for RateGuard safety, auto Spirit/Res constraints, twin stat grouping, and 1-item PoB2 URLs."""

from __future__ import annotations

import asyncio
import base64
import gzip
import json
from typing import Any

from app import live_upgrades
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

    amulet_c = live_upgrades.compute_slot_constraints(audit, "Amulet")
    assert amulet_c == [
        {
            "text": "+45 to Spirit",
            "stat_type": None,
            "min": 45,
            "reason": "Keep current Spirit (+45)",
        }
    ]

    body_c = live_upgrades.compute_slot_constraints(audit, "Body Armour")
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
    req_mods, count_groups, applied = live_upgrades._resolve_required_stats(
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


def test_direct_item_url_matches_pob_trader_pinning():
    base_query = {
        "status": {"option": "securable"},
        "stats": [{"type": "weight", "value": {"min": 28.4}, "filters": [{"id": "explicit.stat_1", "value": {"weight": 2.0}}]}],
        "filters": {"type_filters": {"filters": {"category": {"option": "accessory.amulet"}}}},
    }
    entry = {
        "item": {"name": "Sol Torc", "typeLine": "Gold Amulet"},
        "listing": {
            "account": {"name": "TestSeller"},
            "price": {"amount": 7, "currency": "divine"},
            "weight": 172.3,
        },
    }
    url = live_upgrades._direct_item_url("Conquerors of Wraeclast", entry, "accessory.amulet", query_table=base_query)
    assert "/trade2/search/poe2/Conquerors%20of%20Wraeclast/H4sI" in url
    decoded = _decode_pob_url(url)
    assert decoded["stats"][0]["value"] == {"min": 171, "max": 173}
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
        url = _send.__defaults__[0]  # capture f_url batch count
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

    def fake_compare(_xml, text: str):
        # Item 0 has highest raw DPS but breaks Spirit; Item 1 is safe and cheap (best gain/div).
        if "Item 0" in text:
            return {
                "slots": [
                    {
                        "slot": "Amulet",
                        "before": fake_audit["base"],
                        "after": {**fake_audit["base"], "CombinedDPS": 16000, "SpiritUnreserved": -40},
                    }
                ]
            }
        if "Item 1" in text:
            return {
                "slots": [
                    {
                        "slot": "Amulet",
                        "before": fake_audit["base"],
                        "after": {**fake_audit["base"], "CombinedDPS": 14000, "SpiritUnreserved": -10},
                    }
                ]
            }
        return {
            "slots": [
                {
                    "slot": "Amulet",
                    "before": fake_audit["base"],
                    "after": {**fake_audit["base"], "CombinedDPS": 12500, "SpiritUnreserved": -20},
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
    assert res["sorted_trade_url"] == "https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast/qid"
    assert "/H4sI" in res["winner"]["direct_trade_url"]
    decoded = _decode_pob_url(res["winner"]["direct_trade_url"])
    assert decoded["filters"]["trade_filters"]["filters"]["account"] == {"input": "seller_1"}
    assert decoded["stats"][0]["value"] == {"min": 100, "max": 102}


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

    def fake_compare(_xml, text: str):
        if "Downgrade" in text:
            return {"slots": [{"slot": "Amulet", "before": base_stats, "after": {**base_stats, "CombinedDPS": 9500}}]}
        return {"slots": [{"slot": "Amulet", "before": base_stats, "after": {**base_stats, "CombinedDPS": 10150, "TotalEHP": 20200}}]}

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
    assert "likely overpriced" in res["winner"]["marginal_warning"]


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
    trimmed = live_upgrades._trim_query_complexity(qt, max_total_filters=16)
    types = [g["type"] for g in trimmed["stats"]]
    assert "not" not in types  # empty group removed
    assert "and" in types and "count" in types  # Spirit & Res preserved
    weight_filters = trimmed["stats"][0]["filters"]
    assert len(weight_filters) == 13  # 16 - 1 (res) - 2 (spirit twin IDs)
    assert weight_filters[0]["value"]["weight"] == 32.0
    assert weight_filters[-1]["value"]["weight"] == 20.0
    assert len(qt["stats"][0]["filters"]) == 32  # original untouched

