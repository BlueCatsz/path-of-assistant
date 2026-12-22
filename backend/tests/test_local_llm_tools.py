"""The tools a local model can call: every one runs in-process and must reach the code it wraps."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app import local_llm, local_llm_tools
from app.passive_tree import PassiveTreeEngine
from app.tools import trade_price


def _run(tool: str, /, **arguments):
    return asyncio.run(local_llm_tools.dispatch_local_tool(tool, arguments))


def test_trade_link_and_price_check_pass_one_search_on(monkeypatch):
    """Both used to be called with keyword arguments they do not take, so they failed every time."""
    asked: list[dict] = []

    async def search(spec):
        asked.append(spec)
        return {"url": "https://trade", "spec": spec}

    monkeypatch.setattr(local_llm_tools, "build_trade_search_link", search)
    monkeypatch.setattr(trade_price, "price_check", search)
    monkeypatch.setattr(trade_price, "price_check_enabled", lambda: True)
    wanted = {"category": "ring", "name": "Greentusk", "stats": ["+30 to Spirit"], "max_price": 5, "league": ""}
    for tool in ("poe2_trade_search_link", "poe2_trade_price"):
        assert _run(tool, **wanted)["url"] == "https://trade"
    assert asked == [{"category": "ring", "item_name": "Greentusk", "stats": ["+30 to Spirit"], "max_price": 5}] * 2


def test_every_offered_tool_has_code_and_a_valid_description():
    offered = [t["function"] for t in local_llm_tools.get_local_llm_tools(include_price_check=True)]
    assert len({t["name"] for t in offered}) == len(offered) >= 16
    for tool in offered:
        assert tool["name"].startswith("poe2_") and tool["description"]
        assert set(tool["parameters"].get("required", [])) <= set(tool["parameters"]["properties"])
    assert _run("poe2_no_such_tool") == {"error": "Unknown tool: poe2_no_such_tool"}


def test_upgrades_tool_lists_links_within_the_budget(monkeypatch):
    async def upgrades(build_xml, **options):
        return {"count": 1, "upgrades": [{"slot": "helmet"}], "asked": (build_xml, options)}

    monkeypatch.setattr(local_llm_tools, "stored_build_xml", lambda bid: ("<x/>", None) if bid == "a" else ("", {"error": "no"}))
    monkeypatch.setattr(local_llm_tools, "upgrades_with_links", upgrades)
    assert _run("poe2_pob_upgrades", build_id="b") == {"error": "no"}
    out = _run("poe2_pob_upgrades", build_id="a", slot="helmet", max_price=5, price_currency="divine", limit=99)
    assert out["asked"] == ("<x/>", {"slot": "helmet", "limit": 10, "max_price": 5, "currency": "divine"})


def test_local_build_tools_find_the_newest_or_the_named_build(monkeypatch, tmp_path):
    (tmp_path / "new.xml").write_text("<PathOfBuilding2/>")
    builds = [{"name": "Newest", "path": str(tmp_path / "new.xml")}, {"name": "Old bow", "path": str(tmp_path / "new.xml")}]
    monkeypatch.setattr(local_llm_tools, "find_local_pob2_builds", lambda: builds)
    monkeypatch.setattr(local_llm_tools, "parse_pob_xml", lambda _xml, source_url: {
        "level": 90, "title": source_url, "pob_stats": {},
        "variants": [{"items": [{"slot": "helmet", "name": "Hat", "rarity": "RARE"}],
                      "skills": [{"name": "Arc", "supports": [{"name": "Pierce"}]}],
                      "passives": {"keystones": [{"name": "Chaos Inoculation"}]}}],
    })
    assert _run("poe2_list_local_pob_builds")["count"] == 2
    assert _run("poe2_read_local_pob_build")["name"] == "Newest"
    named = _run("poe2_read_local_pob_build", name="BOW")
    assert named["name"] == "Old bow" and named["keystones"] == ["Chaos Inoculation"]
    assert named["skills"] == [{"name": "Arc", "supports": ["Pierce"]}]
    assert _run("poe2_read_local_pob_build", name="mage")["available"] == ["Newest", "Old bow"]
    monkeypatch.setattr(local_llm_tools, "find_local_pob2_builds", list)
    assert "error" in _run("poe2_read_local_pob_build")


def test_tree_tools_answer_from_the_shipped_tree():
    found = _run("poe2_tree_search", query="Chaos Inoculation", node_type="keystone", limit="3")
    assert "Chaos Inoculation" in json.dumps(found)
    assert _run("poe2_tree_path", targets=["Chaos Inoculation"]) == {"error": "Provide allocated node IDs or start class."}
    assert "error" not in _run("poe2_tree_path", targets=["Chaos Inoculation"], start="Witch")


def test_a_failing_tool_answers_instead_of_ending_the_chat(monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("wiki down")

    monkeypatch.setattr(local_llm_tools, "search_poe2_wiki", broken)
    assert _run("poe2_wiki_search", query="x") == {"error": "tool_failed", "message": "wiki down"}


@pytest.mark.parametrize("size", [10, 50_000])
def test_a_long_result_is_shortened_to_valid_json(size):
    """Cutting the text in the middle handed the model broken JSON."""
    text = local_llm_tools.compact_json({"rows": ["x" * 100] * (size // 100), "text": 'quote " here', "empty": None})
    assert len(text) <= local_llm_tools.MAX_TOOL_RESULT_CHARS
    parsed = json.loads(text)
    assert "empty" not in parsed and ("shortened" in parsed) == (size > 1000)


def test_local_llm_still_offers_both_names():
    assert local_llm.dispatch_local_tool is local_llm_tools.dispatch_local_tool
    assert local_llm.get_local_llm_tools is local_llm_tools.get_local_llm_tools


def test_reachable_means_any_answer_and_is_remembered_for_a_moment(monkeypatch):
    """A server that wants a key (401) runs; one that only fails (500) or refuses the connection does not."""
    asked: list[str] = []
    answers = {"up": 401, "broken": 500}

    class Client:
        def __init__(self, **_options): ...
        def __enter__(self): return self
        def __exit__(self, *_exc): return False

        def get(self, url):
            asked.append(url)
            host = url.split("/")[2]
            if host not in answers:
                raise httpx.ConnectError("refused")
            return httpx.Response(answers[host])

    monkeypatch.setattr(local_llm.httpx, "Client", Client)
    monkeypatch.setattr(local_llm, "_reachability_cache", {})
    assert local_llm.is_local_llm_reachable("http://up")
    assert not local_llm.is_local_llm_reachable("http://broken")
    assert not local_llm.is_local_llm_reachable("http://gone")
    calls = len(asked)
    assert local_llm.is_local_llm_reachable("http://up") and len(asked) == calls
    assert local_llm.is_local_llm_reachable("http://up", use_cache=False) and len(asked) == calls + 1


@pytest.fixture
def switch_tree(tmp_path, monkeypatch):
    """start(1) - Hub(2) - Bridge(3) - Tail(4). For Witches, Bridge becomes "Witch Bridge"."""
    nodes = {
        "1": {"name": "Ranger Start", "classesStart": ["Ranger", "Witch"], "neighbors": ["2"]},
        "2": {"name": "Hub", "neighbors": ["1", "3"]},
        "3": {
            "name": "Bridge",
            "neighbors": ["2", "4"],
            "options": {"Witch": {"id": "9003", "name": "Witch Bridge", "stats": ["+10 to Intelligence"]}},
        },
        "4": {"name": "Tail Notable", "isNotable": True, "neighbors": ["3"]},
    }
    path = tmp_path / "tree.json"
    path.write_text(
        json.dumps(
            {
                "version": "test",
                "classes": [
                    {"name": "Ranger", "ascendancies": ["Deadeye"]},
                    {"name": "Witch", "ascendancies": ["Infernalist"]},
                ],
                "nodes": nodes,
            }
        ),
        encoding="utf-8",
    )
    tree = PassiveTreeEngine(path)
    monkeypatch.setattr(local_llm_tools, "get_passive_tree", lambda: tree)
    return tree


@pytest.mark.anyio
async def test_local_tree_tools_pass_class_through(switch_tree):
    result = await local_llm.dispatch_local_tool(
        "poe2_tree_path",
        {"allocated": ["2"], "targets": ["Witch Bridge"], "class_name": "Witch"},
    )
    assert not result.get("not_found"), result
    assert [str(step.get("id")) for step in result.get("path") or []] == ["3"]


def test_local_tree_tool_schemas_offer_class_and_ascendancy():
    tools = {t["function"]["name"]: t["function"]["parameters"]["properties"] for t in local_llm.get_local_llm_tools()}
    assert {"class_name", "ascendancy"} <= set(tools["poe2_tree_path"])
    assert {"class_name", "ascendancy"} <= set(tools["poe2_tree_nearby"])
    assert "ascendancy" in tools["poe2_tree_search"]
