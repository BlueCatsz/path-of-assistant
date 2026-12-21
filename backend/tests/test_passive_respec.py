from __future__ import annotations

import pathlib
import time

import pytest

from app.passive_respec import (
    analyze_passive_respec,
    build_custom_tree_diff,
    detect_respec_intent,
    extract_tree_diff_directive,
)
from app.pob_engine import pob_engine
from app.pob_parser import parse_pob_xml


def test_parse_pob_xml_extracts_weapon_set_nodes_and_shared_ids():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <PathOfBuilding2>
      <Build level="92" className="Mercenary" ascendClassName="Witchhunter" mainSocketGroup="1"/>
      <Skills activeSkillSet="1"><SkillSet id="1"/></Skills>
      <Items activeItemSet="1"><ItemSet id="1"/></Items>
      <Tree activeSpec="1">
        <Spec nodes="100,101,102,201,202,301,302" classId="9" ascendClassId="2">
          <WeaponSet1 nodes="201,202"/>
          <WeaponSet2 nodes="301,302"/>
        </Spec>
      </Tree>
    </PathOfBuilding2>
    """
    parsed = parse_pob_xml(xml)
    passives = parsed["variants"][0]["passives"]
    assert passives["selected_ids"] == ["100", "101", "102", "201", "202", "301", "302"]
    assert passives["shared_ids"] == ["100", "101", "102"]
    assert passives["weapon_set_nodes"] == {"1": ["201", "202"], "2": ["301", "302"]}


def test_detect_respec_intent_variants():
    assert detect_respec_intent("what crossbow should I buy?") is None

    r1 = detect_respec_intent("What should I respec into right now?")
    assert r1 == {"mode": "respec", "points": 5, "weapon_set": 0, "goal": "no_loss", "follow_guide": True}

    r2 = detect_respec_intent("Where should I put my next 4 points on weapon set 2 for max dps? ignore guide")
    assert r2 == {"mode": "next", "points": 4, "weapon_set": 2, "goal": "dps", "follow_guide": False}

    r3 = detect_respec_intent("Optimize my passive tree for survivability using 6 points on weapon set 1")
    assert r3 == {"mode": "respec", "points": 6, "weapon_set": 1, "goal": "ehp", "follow_guide": True}


def _cached_xml() -> pathlib.Path | None:
    d = pathlib.Path(__file__).resolve().parent.parent / "data" / "pob_builds"
    files = sorted(d.glob("*.xml")) if d.is_dir() else []
    return files[0] if files else None


@pytest.fixture(scope="module", autouse=True)
def _shutdown_pob_engine_after_module():
    yield
    pob_engine.shutdown()


@pytest.mark.skipif(not _cached_xml() or not pob_engine.available(), reason="No local cached PoB2 XML or engine")
def test_analyze_passive_respec_live_on_cached_build():
    xml_path = _cached_xml()
    assert xml_path is not None
    build_xml = xml_path.read_text(encoding="utf-8", errors="replace")
    # 1. Next 4 points (strict no-loss)
    t0 = time.monotonic()
    next_plan = analyze_passive_respec(build_xml, mode="next", points=4, weapon_set=0, goal="no_loss")
    dt_next = time.monotonic() - t0
    assert next_plan["ok"] is True
    assert dt_next < 10.0
    assert len(next_plan["recommendations"]) >= 1
    top_next = next_plan["recommendations"][0]
    assert top_next["dps_pct"] >= -0.05
    assert top_next["ehp_pct"] >= -0.05
    assert top_next["points_added"] <= 4
    assert top_next["remove_nodes"] == []
    assert next_plan["tree_diff"] is not None

    # 2. Respec 5 points (strict no-loss, distinct targets)
    t1 = time.monotonic()
    respec_plan = analyze_passive_respec(build_xml, mode="respec", points=5, weapon_set=0, goal="no_loss", follow_guide=True)
    dt_respec = time.monotonic() - t1
    assert respec_plan["ok"] is True
    assert dt_respec < 10.0
    recs = respec_plan["recommendations"]
    assert len(recs) >= 1
    target_ids = [r["target_id"] for r in recs]
    assert len(target_ids) == len(set(target_ids))  # unique targets
    for r in recs:
        assert r["dps_pct"] >= -0.05
        assert r["ehp_pct"] >= -0.05
        assert r["net_points"] <= 0
        assert all(n["alloc_mode"] == 0 for n in r["remove_nodes"])

    # 3. Weapon Set 1 respec only touches alloc_mode == 1 nodes
    ws1_plan = analyze_passive_respec(build_xml, mode="respec", points=5, weapon_set=1, goal="no_loss")
    assert ws1_plan["ok"] is True
    for r in ws1_plan["recommendations"]:
        assert r["weapon_set"] == 1
        assert all(n["alloc_mode"] == 1 for n in r["remove_nodes"])
        assert all(n["alloc_mode"] == 1 for n in r["add_nodes"])


def test_extract_tree_diff_directive_parses_and_strips():
    raw = (
        "Take **Colossal Weapon** for bigger AoE.\n\n"
        "```tree_diff\n"
        '{"remove": [], "add": ["Colossal Weapon", "Run and Gun"], "weapon_set": 0, "summary": "Map clear AoE"}\n'
        "```\n"
    )
    cleaned, directive = extract_tree_diff_directive(raw)
    assert "tree_diff" not in cleaned
    assert "Take **Colossal Weapon**" in cleaned
    assert directive == {
        "remove": [],
        "add": ["Colossal Weapon", "Run and Gun"],
        "weapon_set": 0,
        "summary": "Map clear AoE",
    }

    plain_text = "Just a normal reply with no passive diff."
    cleaned2, directive2 = extract_tree_diff_directive(plain_text)
    assert cleaned2 == plain_text
    assert directive2 is None


@pytest.mark.skipif(not _cached_xml() or not pob_engine.available(), reason="No local cached PoB2 XML or engine")
def test_build_custom_tree_diff_resolves_followup_nodes_and_evaluates_pob2():
    xml_path = _cached_xml()
    assert xml_path is not None
    build_xml = xml_path.read_text(encoding="utf-8", errors="replace")
    parsed = parse_pob_xml(build_xml)
    # Case 1: Map-clear additions from the user's exact follow-up conversation
    diff_add = build_custom_tree_diff(
        {
            "remove": [],
            "add": ["Colossal Weapon", "Run and Gun", "Adrenaline Rush"],
            "weapon_set": 0,
            "summary": "Map clear AoE & speed",
        },
        loaded_build=parsed,
        build_xml=build_xml,
    )
    assert diff_add is not None
    assert diff_add["mode"] == "next"
    assert diff_add["target_name"] == "Map clear AoE & speed"
    assert len(diff_add["add_ids"]) >= 1
    assert diff_add["before"]["dps"] > 0
    assert diff_add["after"]["dps"] > 0
    assert [n["step"] for n in diff_add["add_nodes"]] == list(range(1, len(diff_add["add_nodes"]) + 1))

    # Case 2: Duplicate-name Weapon Set 1 removal + swap
    diff_swap = build_custom_tree_diff(
        {
            "remove": ["Catapult", "Projectile Speed", "Projectile Speed"],
            "add": ["Bond of the Wolf"],
            "weapon_set": 1,
            "summary": "WS1 Bond of the Wolf swap",
        },
        loaded_build=parsed,
        build_xml=build_xml,
    )
    assert diff_swap is not None
    assert diff_swap["mode"] == "respec"
    assert len(diff_swap["remove_ids"]) == len(set(diff_swap["remove_ids"]))
    assert len(diff_swap["remove_ids"]) >= 2
    assert all(n["alloc_mode"] == 1 for n in diff_swap["remove_nodes"])
    assert len(diff_swap["add_ids"]) >= 1
    assert diff_swap["after"]["dps"] > 0
