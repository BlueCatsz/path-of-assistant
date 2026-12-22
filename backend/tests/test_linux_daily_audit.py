"""Regression tests for edge cases found while auditing integration/linux-daily."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app import debug_trace, live_upgrades, local_llm, passive_respec
from app.economy_cache import EconomyCache, economy_cache, log_price_mismatch
from app.passive_tree import PassiveTreeEngine
from app.tools import trade, trade_price

from tests.test_local_llm import _FakeAsyncClient, _FakeStreamResponse


# --------------------------------------------------------------------------- local LLM


def test_native_ollama_keeps_every_tool_call_across_chunks(monkeypatch):
    """Native Ollama may split calls across chunks; a later chunk must not overwrite an earlier call."""
    recorded: list[dict] = []
    responses = [
        _FakeStreamResponse(
            200,
            [
                json.dumps({"message": {"content": "", "tool_calls": [
                    {"function": {"name": "poe2_tree_search", "arguments": {"query": "A"}}},
                    {"function": {"name": "poe2_tree_search", "arguments": {"query": "B"}}},
                ]}, "done": False}),
                json.dumps({"message": {"content": "", "tool_calls": [
                    {"function": {"name": "poe2_tree_search", "arguments": {"query": "C"}}},
                ]}, "done": False}),
                json.dumps({"done": True}),
            ],
        ),
        _FakeStreamResponse(200, [json.dumps({"message": {"content": "Done."}, "done": False}), json.dumps({"done": True})]),
    ]
    monkeypatch.setattr(local_llm.httpx, "AsyncClient", lambda **kw: _FakeAsyncClient(responses, recorded, **kw))
    queries: list[str] = []

    async def fake_dispatch(name, args):
        queries.append(args.get("query"))
        return {"ok": True}

    monkeypatch.setattr(local_llm, "dispatch_local_tool", fake_dispatch)

    async def _run():
        return [
            ev
            async for ev in local_llm.run_ollama_turn(
                "http://127.0.0.1:11434/v1",
                model="qwen2.5-coder:14b",
                messages=[{"role": "user", "content": "hi"}],
                use_native_ollama=True,
            )
        ]

    events = asyncio.run(_run())
    assert sorted(queries) == ["A", "B", "C"]
    # The assistant turn echoed back to Ollama carries the calls (arguments as objects).
    history = recorded[1]["messages"]
    assistant = next(m for m in history if m["role"] == "assistant")
    assert [c["function"]["arguments"]["query"] for c in assistant["tool_calls"]] == ["A", "B", "C"]
    assert all(m.get("tool_name") == "poe2_tree_search" for m in history if m["role"] == "tool")
    assert events[-1]["type"] == "_turn_result"


def test_extract_text_tool_calls_accepts_string_args_parameters_and_function_wrapper():
    allowed = {"poe2_tree_search"}
    as_string = local_llm._extract_text_tool_calls(
        '{"name": "poe2_tree_search", "arguments": "{\\"query\\": \\"Acrobatics\\"}"}', allowed
    )
    assert json.loads(as_string[0]["function"]["arguments"]) == {"query": "Acrobatics"}

    as_parameters = local_llm._extract_text_tool_calls(
        '{"name": "poe2_tree_search", "parameters": {"query": "Iron Reflexes"}}', allowed
    )
    assert json.loads(as_parameters[0]["function"]["arguments"]) == {"query": "Iron Reflexes"}

    wrapped = local_llm._extract_text_tool_calls(
        '{"function": {"name": "poe2_tree_search", "arguments": {"query": "X"}}}', allowed
    )
    assert wrapped and wrapped[0]["function"]["name"] == "poe2_tree_search"

    assert local_llm._extract_text_tool_calls('{"name": "poe2_tree_search", "arguments": "not json"}', allowed) == []


def test_inline_code_reply_is_not_buffered_like_a_tool_call():
    assert local_llm._could_be_text_tool_call("`") is True
    assert local_llm._could_be_text_tool_call("``") is True
    assert local_llm._could_be_text_tool_call("```json\n{") is True
    assert local_llm._could_be_text_tool_call("`Frost Bomb` is your best") is False


def test_debug_trace_clip_tolerates_non_json_values():
    rec = debug_trace.make_tool_record("x", {}, {"path": Path("/tmp/a.xml")})
    assert "/tmp/a.xml" in rec["output_preview"]


# --------------------------------------------------------------------------- economy cache


def test_mismatch_log_without_path_respects_debug_trace_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("POA_DEBUG_TURNS", "1")
    trace_file = tmp_path / "debug_turns.jsonl"
    monkeypatch.setattr(debug_trace, "TRACE_LOG_PATH", trace_file)

    monkeypatch.setattr(debug_trace, "is_enabled", lambda: False)
    assert log_price_mismatch(item_name="U", local_div=1.0, live_div=10.0) is False
    assert not trace_file.exists()

    monkeypatch.setattr(debug_trace, "is_enabled", lambda: True)
    assert log_price_mismatch(item_name="U", local_div=1.0, live_div=10.0) is True
    payload = json.loads(trace_file.read_text(encoding="utf-8").splitlines()[0])
    assert payload["event"] == "LOCAL_VS_LIVE_MISMATCH"
    assert "ts" in payload


def test_corrupt_economy_cache_file_does_not_crash(tmp_path):
    bad = tmp_path / "economy_cache.json"
    bad.write_text(json.dumps({"entries": [{"name": "X", "div_value": 1}], "chaos_per_div": "oops"}), encoding="utf-8")
    ec = EconomyCache(cache_path=bad)
    assert ec.lookup("X") is None
    assert ec.status()["entries"] == 0


def test_economy_cache_converts_between_currencies(tmp_path):
    f = tmp_path / "economy_cache.json"
    f.write_text(json.dumps({"updated_at": 1, "chaos_per_div": 100.0, "exalted_per_div": 400.0, "entries": []}), encoding="utf-8")
    ec = EconomyCache(cache_path=f)
    assert ec.convert(200, "exalted", "divine") == 0.5
    assert ec.convert(1, "divine", "exalted") == 400.0
    assert ec.convert(3, "div", "divine") == 3.0
    assert ec.convert(5, "mirror", "divine") is None
    assert ec.to_divine(float("nan"), "divine") is None


# --------------------------------------------------------------------------- live upgrades


def test_parse_stat_weights_list_drops_zero_and_invalid_weights():
    out = live_upgrades.parse_stat_weights(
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
    assert live_upgrades.parse_stat_weights("TotalDPS:inf,TotalEHP:0.5") == [{"stat": "TotalEHP", "weightMult": 0.5}]


def test_resolve_pob_slot_offhand_aliases():
    assert live_upgrades.resolve_pob_slot("weapon 2") == "Weapon 2"
    assert live_upgrades.resolve_pob_slot("Off Hand") == "Weapon 2"
    assert live_upgrades.resolve_pob_slot("shield") == "Weapon 2"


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
    monkeypatch.setattr(economy_cache, "league", "Standard")
    monkeypatch.setattr(economy_cache, "convert", lambda amt, frm, to: amt / 400.0 if frm == "exalted" else None)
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


# --------------------------------------------------------------------------- custom tree diffs


@pytest.fixture
def tiny_tree(tmp_path, monkeypatch):
    """start(1) - Hub(2) - Bridge(3) - Tail Notable(4); Bridge(3) - Far Notable(6); Hub(2) - Branch(5)."""
    nodes = {
        "1": {"name": "Ranger Start", "classesStart": ["Ranger"], "neighbors": ["2"]},
        "2": {"name": "Hub", "neighbors": ["1", "3", "5"]},
        "3": {"name": "Bridge", "neighbors": ["2", "4", "6"]},
        "4": {"name": "Tail Notable", "isNotable": True, "neighbors": ["3"]},
        "5": {"name": "Branch", "neighbors": ["2"]},
        "6": {"name": "Far Notable", "isNotable": True, "neighbors": ["3"]},
    }
    path = tmp_path / "tree.json"
    path.write_text(json.dumps({"version": "test", "classes": [{"name": "Ranger", "ascendancies": ["Deadeye"]}], "nodes": nodes}), encoding="utf-8")
    tree = PassiveTreeEngine(path)
    monkeypatch.setattr(passive_respec, "get_passive_tree", lambda: tree)
    return tree


def _build(selected: list[str]) -> dict[str, Any]:
    return {"class_name": "Ranger", "passives": {"selected_ids": selected}}


def test_custom_diff_keeps_removed_node_the_new_route_needs(tiny_tree):
    diff = passive_respec.build_custom_tree_diff(
        {"remove": ["Bridge"], "add": ["Far Notable"]},
        loaded_build=_build(["2", "3", "4"]),
    )
    assert diff is not None
    # Removing Bridge then routing through it would leave Far Notable disconnected.
    assert diff["remove_ids"] == []
    assert diff["add_ids"] == ["6"]
    assert any("Kept Bridge" in w for w in diff["warnings"])
    assert diff["add_nodes"][0]["type"] == "Notable"


def test_custom_diff_warns_about_orphaned_nodes(tiny_tree):
    diff = passive_respec.build_custom_tree_diff({"remove": ["Bridge"]}, loaded_build=_build(["2", "3", "4"]))
    assert diff is not None
    assert diff["remove_ids"] == ["3"]
    assert diff["orphaned_ids"] == ["4"]
    assert any("Tail Notable" in w for w in diff["warnings"])
    # No PoB2 XML -> stats are not claimed as +0%.
    assert diff["evaluated"] is False
    assert "PoB2 stats unavailable" in diff["summary"]


def test_custom_diff_reports_unresolved_and_ignores_tiny_partial_names(tiny_tree):
    diff = passive_respec.build_custom_tree_diff(
        {"remove": ["a", "Branch"], "add": ["Nonexistent Keystone"]},
        loaded_build=_build(["2", "3", "5"]),
    )
    assert diff is not None
    assert diff["remove_ids"] == ["5"]
    assert "a" in diff["unresolved"]
    assert any("Nonexistent Keystone" in u for u in diff["unresolved"])
    assert diff["orphaned_ids"] == []


# --------------------------------------------------------------------------- weighted trade links / VRAM status


def test_weighted_trade_query_skips_zero_weights_and_keeps_negative():
    from tests.test_live_upgrades import _fake_stats_data

    data = {"stats": _fake_stats_data(), "leagues": [{"id": "Standard", "text": "Standard"}], "items": []}
    spec = {
        "stat_mode": "weight",
        "stats": [
            {"text": "+#% total to Lightning Resistance", "weight": 0},
            {"text": "+#% total to Fire Resistance", "weight": -2},
        ],
    }
    link = trade.build_trade_query(spec, data)
    weights = {
        f["id"]: f["value"]["weight"]
        for g in link["query"]["query"]["stats"]
        if g.get("type") == "weight"
        for f in g["filters"]
    }
    assert "pseudo.pseudo_total_lightning_resistance" not in weights
    assert weights.get("pseudo.pseudo_total_fire_resistance") == -2.0


def test_local_llm_status_tolerates_malformed_sizes(monkeypatch):
    class _Resp:
        status_code = 200

        def json(self):
            return {"models": [{"name": "qwen", "size_vram": "n/a", "size": 4.5e9}]}

    class _Client:
        def __init__(self, **_kw): pass
        def __enter__(self): return self
        def __exit__(self, *_a): return False
        def get(self, _url): return _Resp()

    monkeypatch.setattr(local_llm.httpx, "Client", _Client)
    status = local_llm.get_local_llm_status("http://127.0.0.1:11434/v1")
    assert status["reachable"] is True
    assert status["loaded_models"][0]["size_vram_bytes"] == 0
    assert status["loaded_models"][0]["size_bytes"] == 4_500_000_000
