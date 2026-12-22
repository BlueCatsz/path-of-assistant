"""Follow-ups after syncing with upstream: class-specific trees in fork code, tool-call fragments."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app import local_llm, passive_respec
from app.passive_tree import PassiveTreeEngine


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
    monkeypatch.setattr(passive_respec, "get_passive_tree", lambda: tree)
    monkeypatch.setattr(local_llm, "get_passive_tree", lambda: tree)
    return tree


def _build(class_name: str, ascendancy: str = "") -> dict[str, Any]:
    return {"class_name": class_name, "ascendancy": ascendancy, "passives": {"selected_ids": ["2", "3"]}}


def test_custom_diff_uses_the_characters_class_tree(switch_tree):
    diff = passive_respec.build_custom_tree_diff({"remove": ["Witch Bridge"]}, loaded_build=_build("Witch"))
    assert diff is not None
    assert diff["remove_ids"] == ["3"]
    assert diff["remove_nodes"][0]["name"] == "Witch Bridge"
    assert diff["unresolved"] == []


def test_custom_diff_resolves_class_from_ascendancy(switch_tree):
    diff = passive_respec.build_custom_tree_diff(
        {"remove": ["Witch Bridge"]}, loaded_build=_build("", "Infernalist")
    )
    assert diff is not None
    assert diff["remove_ids"] == ["3"]


def test_custom_diff_other_class_does_not_see_witch_names(switch_tree):
    # A Ranger's node 3 is plain "Bridge": nothing resolves, so there is no diff to draw.
    assert passive_respec.build_custom_tree_diff({"remove": ["Witch Bridge"]}, loaded_build=_build("Ranger")) is None
    diff = passive_respec.build_custom_tree_diff({"remove": ["Bridge"]}, loaded_build=_build("Ranger"))
    assert diff is not None
    assert diff["remove_ids"] == ["3"]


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


# --------------------------------------------------------------------------- streamed tool-call fragments


def _feed(deltas: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Accumulate deltas the same way run_ollama_turn does."""
    acc_all: dict[int, dict[str, Any]] = {}
    for tc in deltas:
        idx = local_llm._tool_call_index(tc, acc_all)
        acc = acc_all.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
        if tc.get("id"):
            acc["id"] = tc["id"]
        fn = tc.get("function") or {}
        if fn.get("name") and acc["function"]["name"] != fn["name"]:
            acc["function"]["name"] += fn["name"]
        if fn.get("arguments"):
            acc["function"]["arguments"] += fn["arguments"]
    return acc_all


def test_repeated_name_on_every_fragment_stays_one_call():
    acc = _feed(
        [
            {"function": {"name": "poe2_wiki_search", "arguments": '{"query": '}},
            {"function": {"name": "poe2_wiki_search", "arguments": '"Spirit"}'}},
        ]
    )
    assert len(acc) == 1
    assert acc[0]["function"]["name"] == "poe2_wiki_search"
    assert json.loads(acc[0]["function"]["arguments"]) == {"query": "Spirit"}


def test_same_tool_twice_as_whole_calls_stays_two_calls():
    acc = _feed(
        [
            {"function": {"name": "poe2_wiki_search", "arguments": '{"query": "Spirit"}'}},
            {"function": {"name": "poe2_wiki_search", "arguments": '{"query": "Armour"}'}},
        ]
    )
    assert [json.loads(c["function"]["arguments"])["query"] for c in acc.values()] == ["Spirit", "Armour"]


def test_same_id_on_fragments_stays_one_call():
    acc = _feed(
        [
            {"id": "c1", "function": {"name": "poe2_tree_search", "arguments": '{"q'}},
            {"id": "c1", "function": {"name": "poe2_tree_search", "arguments": 'uery": "Hub"}'}},
        ]
    )
    assert len(acc) == 1
    assert acc[0]["function"]["name"] == "poe2_tree_search"
