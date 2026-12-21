"""Weapon-set passives: PoB2 lists both sets among the allocated nodes, but only one set applies."""

from __future__ import annotations

import json

import pytest

import app.passive_tree as passive_tree_mod
from app.agent import _format_passive_tree
from app.passive_tree import PassiveTreeEngine
from app.pob_parser import parse_pob_xml


def _xml(item_set_attrs: str = "") -> str:
    return (
        "<PathOfBuilding2><Build/>"
        f'<Items activeItemSet="1"><ItemSet id="1" {item_set_attrs}/></Items>'
        '<Tree activeSpec="1"><Spec nodes="101,102,103,104,105">'
        '<WeaponSet1 nodes="103,104"/><WeaponSet2 nodes="105"/>'
        "</Spec></Tree></PathOfBuilding2>"
    )


def test_parser_keeps_each_weapon_sets_nodes_and_the_active_set():
    passives = parse_pob_xml(_xml())["variants"][0]["passives"]
    assert passives["selected_ids"] == ["101", "102", "103", "104", "105"]
    assert passives["weapon_set_nodes"] == {"1": ["103", "104"], "2": ["105"]}
    assert passives["active_weapon_set"] == 1


def test_parser_active_set_follows_the_selected_weapon_set():
    passives = parse_pob_xml(_xml('weaponSet="2"'))["variants"][0]["passives"]
    assert passives["active_weapon_set"] == 2


def test_parser_without_weapon_sets_has_no_split():
    xml = '<PathOfBuilding2><Build/><Tree activeSpec="1"><Spec nodes="101,102"/></Tree></PathOfBuilding2>'
    assert parse_pob_xml(xml)["variants"][0]["passives"]["weapon_set_nodes"] == {}


@pytest.fixture
def tiny_tree(tmp_path, monkeypatch):
    nodes = {
        "1": {"name": "Ranger Start", "classesStart": ["Ranger"], "neighbors": ["2"]},
        "2": {"name": "Hub", "stats": ["+5 to Strength"], "neighbors": ["1", "3", "4"]},
        "3": {"name": "Set One Notable", "isNotable": True, "stats": ["+20% Attack Speed"], "neighbors": ["2"]},
        "4": {"name": "Set Two Notable", "isNotable": True, "stats": ["+40% Armour"], "neighbors": ["2"]},
    }
    path = tmp_path / "tree.json"
    path.write_text(
        json.dumps({"version": "test", "classes": [{"name": "Ranger", "ascendancies": []}], "nodes": nodes}),
        encoding="utf-8",
    )
    tree = PassiveTreeEngine(path)
    monkeypatch.setattr(passive_tree_mod, "get_passive_tree", lambda: tree)
    return tree


def _line(lines: list[str], prefix: str) -> str:
    return next((line for line in lines if line.startswith(prefix)), "")


def test_prompt_counts_only_the_active_weapon_set(tiny_tree):
    passives = {
        "selected_ids": ["2", "3", "4"],
        "weapon_set_nodes": {"1": ["3"], "2": ["4"]},
        "active_weapon_set": 1,
    }
    lines = _format_passive_tree(passives, class_name="Ranger")
    notables = _line(lines, "- **Notables:**")
    assert "Set One Notable" in notables
    assert "Set Two Notable" not in notables
    assert "Set 1: 1 nodes (active" in _line(lines, "- **Weapon set passives:**")
    assert "Set Two Notable" in _line(lines, "- **Weapon Set 2 only:**")


def test_prompt_follows_the_second_set_when_it_is_active(tiny_tree):
    passives = {
        "selected_ids": ["2", "3", "4"],
        "weapon_set_nodes": {"1": ["3"], "2": ["4"]},
        "active_weapon_set": 2,
    }
    lines = _format_passive_tree(passives, class_name="Ranger")
    assert "Set Two Notable" in _line(lines, "- **Notables:**")
    assert "Set One Notable" in _line(lines, "- **Weapon Set 1 only:**")


def test_prompt_without_weapon_sets_is_unchanged(tiny_tree):
    lines = _format_passive_tree({"selected_ids": ["2", "3", "4"]}, class_name="Ranger")
    notables = _line(lines, "- **Notables:**")
    assert "Set One Notable" in notables and "Set Two Notable" in notables
    assert not _line(lines, "- **Weapon set passives:**")
