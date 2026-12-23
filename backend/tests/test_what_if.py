"""`pob-try`: the chat model may change any part of a copy of the build, and PoB2 calculates it."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app import agent, local_llm, local_llm_tools
from app.config import Settings
from app.pob_engine import PobEngine, find_pob2_install, pob_engine
from app.tools import pob_try
from app.tools.pob_try import parse_gem_change, parse_minion, what_if

SPARK_BUILD = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2>'
    '<Build level="40" className="Ranger" ascendClassName="None" targetVersion="0_1" mainSocketGroup="1"/><Items/>'
    '<Skills activeSkillSet="1"><SkillSet id="1">'
    '<Skill enabled="true"><Gem enabled="true" level="10" quality="0" nameSpec="Spark"/></Skill>'
    '<Skill enabled="true"><Gem enabled="true" level="1" quality="0" nameSpec="Fireball"/></Skill>'
    "</SkillSet></Skills><Tree/><Config/></PathOfBuilding2>"
)

RANGER = 2  # the class's number in PoB2's tree


def _side(dps: float, *, skill: str = "Spark", stat: str = "CombinedDPS", rows: list | None = None, **stats) -> dict:
    return {
        "stats": {"CombinedDPS": dps, "TotalEHP": 1000.0, "FireResist": 75, **stats},
        "dps_stat": stat, "rows": rows or [], "main_skill": skill,
    }


@pytest.fixture
def asked(monkeypatch):
    """What the engine was asked; a test puts PoB2's answer in ``asked["answer"]``."""
    seen: dict = {"answer": None}

    def engine_what_if(_xml, setup, changes):
        seen.update(setup=setup, changes=changes)
        return seen["answer"]

    monkeypatch.setattr(pob_try, "stored_build_xml", lambda build: ("<x/>", None))
    monkeypatch.setattr(pob_engine, "what_if", engine_what_if)
    monkeypatch.setattr(pob_engine, "shutdown", lambda: None)
    return seen


@pytest.mark.parametrize(("text", "change"), [
    ("Spark: Old I -> New II", {"skill": "Spark", "remove": "Old I", "add": "New II"}),
    ("Spark: Old -> New level 3 quality 20", {"skill": "Spark", "remove": "Old", "add": "New", "level": 3, "quality": 20}),
    ("#8: + New", {"skill": "#8", "add": "New"}),
    ("Spark: - Old", {"skill": "Spark", "remove": "Old"}),
    ("Spark: Spark level 21", {"skill": "Spark", "add": "Spark", "level": 21}),
    ("Companion: Wolf: - Old", {"skill": "Companion: Wolf", "remove": "Old"}),
    ("new: Fireball level 18 quality 20 + Fire Attunement", {
        "new": [{"name": "Fireball", "level": 18, "quality": 20}, {"name": "Fire Attunement"}],
    }),
])
def test_gem_changes_are_read(text, change):
    assert parse_gem_change(text) == change


@pytest.mark.parametrize("text", ["", "Spark", "Spark: Elemental Focus", "Spark: ->", "Spark: Old ->", ": + New", "Spark: - Old level 3", "new: ", "new: A -> B", "new: A + "])
def test_an_unclear_gem_change_is_refused_with_the_format(text):
    with pytest.raises(ValueError, match="<old gem> -> <new gem>"):
        parse_gem_change(text)


def test_minions_are_read_and_an_unclear_one_is_refused():
    assert parse_minion("Companion: Wolf -> Bear") == {"skill": "Companion: Wolf", "minion": "Bear"}
    assert parse_minion("Sniper -> Sniper using Gas Arrow") == {"skill": "Sniper", "minion": "Sniper", "using": "Gas Arrow"}
    for text in ("Bear", "Companion ->", "-> Bear"):
        with pytest.raises(ValueError, match="<skill> -> <minion>"):
            parse_minion(text)


def test_skill_and_config_count_for_both_sides(asked):
    asked["answer"] = {
        "setup": ["Config a: true -> false"], "changes": ["Spark: X -> Y"], "warnings": [], "config": ["b = 3"],
        "saved": _side(500), "before": _side(400), "after": _side(440, FireResist=60, ReqStr=50, Str=40),
    }
    result = what_if("b", config=["a=false"], gems=["Spark: X -> Y"])
    assert asked["setup"] == {"config": [{"name": "a", "value": "false"}]}
    assert (result["dps_before"], result["dps_after"], result["dps_pct"]) == (400, 440, 10.0)
    assert result["tested"] == ["Spark: X -> Y"] and result["measured_with"] == ["Config a: true -> false"]
    assert result["as_saved"]["dps"] == 500 and "b = 3" not in str(result)
    assert result["breaks"] == ["Fire Resistance falls from 75% to 60%.", "Needs 50 Strength, the character has 40."]


def test_without_a_setup_nothing_is_said_about_one(asked):
    asked["answer"] = {
        "setup": [], "changes": ["Config a: true -> false"], "warnings": [], "config": [],
        "saved": _side(500), "before": _side(500), "after": _side(400),
    }
    result = what_if("b", config=["a=false"])
    assert (result["dps_before"], result["dps_after"], result["tested"]) == (500, 400, ["Config a: true -> false"])
    assert "measured_with" not in result and "as_saved" not in result


def test_a_named_skill_is_measured_instead_of_full_dps(asked):
    side = _side(100, stat="FullDPS", FullDPS=900.0)
    asked["answer"] = {"setup": [], "changes": ["x"], "warnings": [], "config": [], "saved": side, "before": side, "after": side}
    assert what_if("b", mods=["x"])["dps_before"] == 900
    named = what_if("b", mods=["x"], main_skill="Spark")
    assert (named["dps_of"], named["dps_before"]) == ("Spark", 100)


def test_no_change_and_another_measured_skill_are_said(asked):
    asked["answer"] = {
        "setup": [], "changes": ["x"], "warnings": ["from PoB2"], "config": [],
        "saved": _side(1), "before": _side(1), "after": _side(1, skill="Fireball"),
    }
    warnings = what_if("b", mods=["x"])["warnings"]
    assert warnings[0] == "from PoB2" and "not the same skill" in warnings[1] and "no change at all" in warnings[2]


@pytest.mark.parametrize(("config", "warned"), [(["conditionEnemyFrozen (Is the enemy Frozen?) = true"], True), ([], False)])
def test_a_change_that_ends_a_condition_the_config_counts_is_pointed_out(asked, config, warned):
    def freeze(value):
        return [{"stat": "FreezeBuildupAvg", "label": "Freeze Buildup", "value": value}]

    before = _side(100, rows=freeze(1.2))
    asked["answer"] = {
        "setup": [], "changes": ["x"], "warnings": [], "config": config,
        "saved": before, "before": before, "after": _side(120, rows=freeze(0)),
    }
    assert any("conditionEnemyFrozen=false" in w for w in what_if("b", gems=["Spark: A -> B"])["warnings"]) is warned


def test_a_refused_change_says_why(asked, monkeypatch):
    monkeypatch.setattr(pob_engine, "last_error", "PoB2 has no gem 'Foo'.")
    assert what_if("b", gems=["Spark: + Foo"]) == {"ok": False, "error": "refused", "message": "PoB2 has no gem 'Foo'."}
    assert what_if("b", config=["conditionEnemyFrozen"])["error"] == "bad_request"
    assert what_if("b", gems=["nonsense"])["error"] == "bad_request"


def test_what_if_refuses_an_unknown_build():
    assert "error" in what_if("../../etc/passwd", mods=["x"])


@pytest.mark.parametrize(("arguments", "called"), [
    (["--item", "a", "--item", "b", "--slot", "Belt"], ("items", ["a", "b"], "Belt")),
    (["--item", "a", "--item", "b", "--slot", "Ring 1", "--slot", "Ring 2", "--together"], ("what_if", ["a", "b"], ["Ring 1", "Ring 2"])),
    (["--item", "a", "--gem", "Spark: - X"], ("what_if", ["a"], None)),
    (["--config", "a=false"], ("what_if", None, None)),
])
def test_command_line_compares_items_alone_and_the_rest_together(monkeypatch, capsys, arguments, called):
    from scripts import poe2_tool

    seen = []
    monkeypatch.setattr(poe2_tool, "try_items", lambda _id, items, slot=None: seen.append(("items", items, slot)) or {})
    monkeypatch.setattr(poe2_tool, "what_if", lambda _id, items, slots, **_: seen.append(("what_if", items, slots)) or {})
    monkeypatch.setattr(poe2_tool.pob_engine, "shutdown", lambda: None)
    monkeypatch.setattr(sys, "argv", ["poe2_tool.py", "pob-try", "--id", "b", *arguments])
    poe2_tool.main()
    assert seen == [called]


def test_command_line_needs_a_change(monkeypatch, capsys):
    from scripts import poe2_tool

    monkeypatch.setattr(sys, "argv", ["poe2_tool.py", "pob-try", "--id", "b"])
    poe2_tool.main()
    assert json.loads(capsys.readouterr().out)["error"] == "bad_request"


@pytest.mark.anyio
async def test_the_local_model_has_the_same_tool(monkeypatch):
    seen = {}
    monkeypatch.setattr(local_llm_tools, "what_if", lambda build, **options: seen.update(options, build=build) or {"ok": True})
    assert "poe2_pob_try" in {t["function"]["name"] for t in local_llm.get_local_llm_tools()}
    arguments = {"build_id": "b", "main_skill": "Spark", "config": ["a=1"], "gems": "not a list"}
    assert await local_llm.dispatch_local_tool("poe2_pob_try", arguments) == {"ok": True}
    assert seen == {"build": "b", "main_skill": "Spark", "config": ["a=1"]}


def test_the_compact_prompt_leaves_the_reporting_rules_to_the_tool(monkeypatch, asked):
    monkeypatch.setattr(agent, "get_settings", lambda: Settings(_env_file=None, context_profile="compact"))
    prompt = agent._build_system_prompt("wiki_only", "agy")
    assert "--main-skill" in prompt and "Never switch on a condition" in prompt and agent._WHAT_IF_GUIDANCE not in prompt
    asked["answer"] = {"setup": [], "changes": ["x"], "warnings": [], "config": [], **dict.fromkeys(("saved", "before", "after"), _side(1))}
    assert "breaks and warnings" in what_if("b", mods=["x"])["how_to_report"]


def test_the_prompt_explains_the_what_if(monkeypatch):
    monkeypatch.setattr(agent, "get_settings", lambda: Settings(_env_file=None, context_profile="full"))
    prompt = agent._build_system_prompt("wiki_only", "agy")
    assert all(flag in prompt for flag in ("--main-skill", "--config", "--gem", "--add-passive", "`breaks`"))
    assert "poe2_pob_try" in agent._build_system_prompt("wiki_only", "ollama")


def test_only_noticeable_side_stats_are_returned(asked):
    """The model repeats what it is given: parts of the DPS and tiny changes made every answer a wall of numbers."""
    def rows(**values):
        return [{"stat": label, "label": label.replace("_", " "), "value": value} for label, value in values.items()]

    before = _side(100.4, rows=rows(Hit_DPS=90, Average_Damage=50, Life=1000, Freeze_Buildup=1.2, Movement_Speed=30))
    after = _side(120.6, rows=rows(Hit_DPS=99, Average_Damage=60, Life=990, Freeze_Buildup=0.8, Movement_Speed=30))
    asked["answer"] = {"setup": [], "changes": ["x"], "warnings": [], "config": [], "saved": before, "before": before, "after": after}
    result = what_if("b", mods=["x"])
    assert [row["label"] for row in result["other_stats"]] == ["Freeze Buildup"]
    assert (result["dps_before"], result["dps_after"], result["dps_pct"]) == (100, 121, 20.1)


def test_every_message_asks_for_a_plain_short_answer():
    """Also a follow-up in a chat whose first prompt did not say it yet."""
    history = [{"role": "user", "content": "Is it worth it?"}]
    assert agent._ANSWER_STYLE in agent._build_fresh_prompt(history, "wiki_only", provider="agy")
    assert agent._ANSWER_STYLE in agent._build_resumed_prompt("Is it worth it?", context_changed=False)
    assert agent._ANSWER_STYLE in str(agent._build_ollama_messages(history, "wiki_only"))


def test_the_engine_defines_each_function_once():
    lua = (Path(pob_try.__file__).parents[1] / "pob_engine" / "headless.lua").read_text(encoding="utf-8")
    names = re.findall(r"^\s*function (poa_\w+)", lua, re.MULTILINE)
    assert len(names) == len(set(names))


@pytest.fixture(scope="module")
def engine():
    engine = PobEngine()
    yield engine
    engine.shutdown()


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
class TestRealPob2:
    def _run(self, engine, setup=None, changes=None):
        result = engine.what_if(SPARK_BUILD, setup or {}, changes or {})
        assert result, engine.last_error
        assert result["restored"]
        return result

    def _dps(self, side):
        return side["stats"]["CombinedDPS"]

    def test_gem_level_and_support(self, engine):
        result = self._run(engine, changes={"gems": [{"skill": "Spark", "add": "Spark", "level": 15}]})
        assert self._dps(result["after"]) > self._dps(result["before"]) == self._dps(result["saved"]) > 0
        result = self._run(engine, changes={"gems": [{"skill": "Spark", "add": "Feeding Frenzy I"}]})
        assert any("cannot support Spark" in w for w in result["warnings"])

    def test_main_skill_and_config_are_the_setup_of_both_sides(self, engine):
        setup = {"main_skill": "Fireball", "config": [{"name": "enemyIsBoss", "value": "none"}]}
        result = self._run(engine, setup, {"mods": ["100% increased Spell Damage"]})
        assert result["saved"]["main_skill"] == "Spark"
        assert result["before"]["main_skill"] == result["after"]["main_skill"] == "Fireball"
        assert self._dps(result["after"]) > self._dps(result["before"])
        assert any(line.startswith("enemyIsBoss") and line.endswith("= None") for line in result["config"])

    def test_config_with_a_named_skill_compares_that_skill_with_itself(self, engine):
        """Not Spark as saved with Fireball without the condition: that once read as +406% for a loss."""
        setup = {"main_skill": "Fireball", "config": [{"name": "enemyIsBoss", "value": "None"}]}
        result = self._run(engine, setup)
        assert result["before"]["main_skill"] == result["after"]["main_skill"] == "Fireball"
        assert result["setup"] == ["Main skill: Spark -> Fireball"]
        assert len(result["changes"]) == 1 and result["changes"][0].startswith("Config enemyIsBoss")

    def test_the_main_skill_alone_is_compared_with_the_saved_one(self, engine):
        result = self._run(engine, {"main_skill": "Fireball"})
        assert (result["before"]["main_skill"], result["after"]["main_skill"]) == ("Spark", "Fireball")
        assert result["setup"] == [] and result["changes"] == ["Main skill: Spark -> Fireball"]

    def test_what_is_already_so_is_not_called_a_change(self, engine):
        setup = {"main_skill": "Spark", "config": [{"name": "conditionEnemyShocked", "value": "false"}]}
        result = self._run(engine, setup)
        assert result["setup"] == [] and result["changes"] == []
        assert any("conditionEnemyShocked" in w and "is already false" in w for w in result["warnings"])

    def test_items_and_passives_together(self, engine):
        state = engine.tree_state(SPARK_BUILD, 6)
        notable = next(n for n in state["nodes"] if n["type"] == "Notable" and not n["alloc"])
        ring = "Rarity: RARE\nTest Loop\nAmethyst Ring\n+80 to maximum Life"
        changes = {"items": [{"item": ring, "slot": "ring 2"}], "passives": {"add": [str(notable["id"])]}}
        result = self._run(engine, changes=changes)
        assert result["after"]["stats"]["Life"] >= result["before"]["stats"]["Life"] + 80
        taken, worn = result["changes"]
        assert taken.startswith(f"Take {notable['name']} (") and worn == "Ring 2: empty -> Test Loop, Amethyst Ring"

    @pytest.mark.parametrize(("setup", "changes", "message"), [
        ({"main_skill": "Arc"}, {}, "no skill 'Arc'. It has: #1 Spark; #2 Fireball"),
        ({"config": [{"name": "enemyFrozen", "value": "true"}]}, {}, "conditionEnemyFrozen"),
        ({"config": [{"name": "conditionEnemyFrozen", "value": "maybe"}]}, {}, "true or false"),
        ({}, {"gems": [{"skill": "Spark", "add": "Elemental Fokus"}]}, "Elemental Focus"),
        ({}, {"gems": [{"skill": "Spark", "remove": "Fireball"}]}, "has no gem 'Fireball'"),
        ({}, {"passives": {"remove": ["Deep Freeze"]}}, "has not taken"),
        ({}, {"mods": ["makes tea"]}, "cannot read the mod"),
        ({}, {"gems": [{"new": [{"name": "Fire Attunement"}]}]}, "is a support: name the skill gem first"),
        ({}, {"gems": [{"new": [{"name": "Arc"}, {"name": "Fireball"}]}]}, "not a support"),
        ({}, {"minions": [{"skill": "Spark", "minion": "Bear"}]}, "'Spark' summons no minion"),
        ({}, {"passives": {"add": ["set 5: Splinters"]}}, "no weapon set 5"),
        ({}, {"passives": {"add": ["set 1: Chaos Inoculation"]}}, "always counts for every weapon set"),
        ({}, {"items": [{"item": "Rarity: RARE\nTest Loop\nAmethyst Ring"}]}, "Ring 1 or Ring 2"),
    ])
    def test_a_wrong_name_is_refused_with_what_exists(self, engine, setup, changes, message):
        assert engine.what_if(SPARK_BUILD, setup, changes) is None
        assert message in engine.last_error

    def _by_hand(self, engine, *edits):
        """PoB2's numbers for the build with the change written into its file by hand."""
        xml = SPARK_BUILD
        for old, new in edits:
            assert old in xml
            xml = xml.replace(old, new, 1)
        return engine.what_if(xml, {}, {})["saved"]["stats"]

    def test_a_new_skill_gives_the_numbers_of_one_added_by_hand(self, engine):
        gems = [{"new": [{"name": "Arc", "level": 9, "quality": 20}, {"name": "Rapid Casting I"}]}]
        written = (
            '<Skill enabled="true"><Gem enabled="true" level="9" quality="20" nameSpec="Arc"/>'
            '<Gem enabled="true" level="1" quality="0" nameSpec="Rapid Casting I"/></Skill>'
        )
        measured = self._run(engine, {"main_skill": "Arc"}, {"gems": gems})
        by_hand = self._by_hand(engine, ("</SkillSet>", written + "</SkillSet>"), ('mainSocketGroup="1"', 'mainSocketGroup="3"'))
        assert (measured["before"]["main_skill"], measured["after"]["main_skill"]) == ("Spark", "Arc")
        assert self._dps(measured["after"]) == pytest.approx(by_hand["CombinedDPS"]) and by_hand["CombinedDPS"] > 0
        beside = self._run(engine, {}, {"gems": gems})
        assert self._dps(beside["after"]) == pytest.approx(self._by_hand(engine, ("</SkillSet>", written + "</SkillSet>"))["CombinedDPS"])
        assert any("damage of Arc is not in these numbers" in w for w in beside["warnings"])

    def test_a_passive_for_the_other_weapon_set_does_not_count(self, engine):
        evasion = next(
            n["id"] for n in engine.tree_state(SPARK_BUILD, 6)["nodes"]
            if n["type"] == "Notable" and not n["alloc"] and any("increased Evasion Rating" in line for line in n["stats"])
        )

        def after(prefix):
            result = self._run(engine, changes={"passives": {"add": [f"{prefix}{evasion}"]}, "mods": ["+500 to Evasion Rating"]})
            return result, result["after"]["stats"]["Evasion"]

        everywhere, first, second = after(""), after("set 1: "), after("set 2: ")
        assert everywhere[1] == first[1] != second[1]
        assert "for weapon set 2" in second[0]["changes"][0]
        assert any("weapon set 2 do not count here" in w for w in second[0]["warnings"])

    def _way(self, nodes, goal, avoid=()):
        """The shortest way from the start of the class to ``goal``, both included."""
        ways, seen = [[id_] for id_, node in nodes.items() if node["alloc"]], set(avoid)
        while ways[0][-1] != goal:
            way = ways.pop(0)
            for link in nodes[way[-1]]["links"]:
                if link in nodes and link not in seen:
                    seen.add(link)
                    ways.append([*way, link])
        return ways[0]

    def _with_tree(self, taken, for_set_2=(), intelligence=()):
        ids, second, chosen = (",".join(map(str, part)) for part in ([*taken, *for_set_2], for_set_2, intelligence))
        return SPARK_BUILD.replace("<Tree/>", (
            f'<Tree activeSpec="1"><Spec classInternalId="{RANGER}" ascendancyInternalId="" nodes="{ids}"><WeaponSet2 nodes="{second}"/>'
            f'<Overrides><AttributeOverride strNodes="" dexNodes="" intNodes="{chosen}"/></Overrides></Spec></Tree>'
        ))

    def test_the_points_count_the_way_to_a_passive_and_those_behind_it(self, engine):
        nodes = {n["id"]: n for n in engine.tree_state(SPARK_BUILD, 6)["nodes"]}
        notable = next(n["id"] for n in nodes.values() if n["type"] == "Notable" and not n["alloc"])
        way = self._way(nodes, notable)
        result = self._run(engine, changes={"passives": {"add": [str(notable)]}})
        assert result["passive_points"] == len(way) - 1 > 1

        back = engine.what_if(self._with_tree(way), {}, {"passives": {"remove": [str(way[1])]}})
        assert back["passive_points"] == len(way) - 1
        assert self._dps(back["before"]) == pytest.approx(self._dps(result["after"]))
        assert self._dps(back["after"]) == pytest.approx(self._dps(result["before"]))

    def _travel_way(self, engine):
        """A way of a start, one passive and four travel passives."""
        nodes = {n["id"]: n for n in engine.tree_state(SPARK_BUILD, 6)["nodes"]}
        ways = (self._way(nodes, id_) for id_, node in nodes.items() if not node["alloc"])
        return next(way for way in ways if len(way) == 6 and all(nodes[i].get("attribute") for i in way[2:]))

    def test_a_way_through_a_weapon_set_counts_its_passives_and_keeps_their_attributes(self, engine):
        way = self._travel_way(engine)
        branch, goal = way[2:-1], way[-1]
        build = self._with_tree(way[:2], for_set_2=branch, intelligence=branch)
        result = engine.what_if(build, {}, {"passives": {"add": [str(goal)], "attribute": "Strength"}})
        assert result["passive_points"] == 4
        assert result["warnings"] == [
            "The way leads through weapon set 2: its passives on the way (3) become normal ones and cost normal points."
        ]
        by_hand = engine.what_if(self._with_tree(way[:-1], intelligence=branch), {}, {})["saved"]["stats"]
        after = result["after"]["stats"]
        assert (after["Int"], after["Str"]) == (by_hand["Int"], by_hand["Str"] + 5)

    def test_a_shorter_way_beside_a_weapon_set_is_taken(self, engine):
        nodes = {n["id"]: n for n in engine.tree_state(SPARK_BUILD, 14)["nodes"]}
        goal = 97  # on a loop of the tree
        way = self._way(nodes, goal)
        detour = self._way(nodes, goal, avoid=way[1:-1])
        assert len(detour) > len(way)
        result = engine.what_if(self._with_tree(way[:1], detour[1:-1]), {}, {"passives": {"add": [str(goal)]}})
        assert result["passive_points"] == len(way) - 1
        assert not any("leads through" in w for w in result["warnings"])

    @pytest.mark.parametrize(("chosen", "wanted", "gives"), [(0, None, "Strength"), (2, None, "Intelligence"), (2, "dexterity", "Dexterity")])
    def test_new_attribute_passives_give_what_the_build_has_most_of(self, engine, chosen, wanted, gives):
        way = self._travel_way(engine)
        passives = {"add": [str(way[-1])], "attribute": wanted}
        result = engine.what_if(self._with_tree(way[:2 + chosen], intelligence=way[2:2 + chosen]), {}, {"passives": passives})
        stat = gives[:3]
        assert result["after"]["stats"][stat] - result["before"]["stats"][stat] == 5 * (4 - chosen)
        assert any(f"count as {gives}: run again with --attribute" in w for w in result["warnings"]) == (wanted is None)

    def test_the_minion_is_chosen_like_in_the_list_of_pob2(self, engine):
        beast = {"skill": "Companion", "minion": "Hungry Wolf"}
        result = self._run(
            engine, {"main_skill": "Companion"}, {"gems": [{"new": [{"name": "Companion", "level": 10}]}], "minions": [beast]}
        )
        wolf = "Metadata/Monsters/Wolves/Wolf1"
        by_hand = self._by_hand(
            engine,
            ('mainSocketGroup="1"/>', f'mainSocketGroup="3"><BeastCompanion id="{wolf}"/></Build>'),
            ("</SkillSet>", '<Skill enabled="true"><Gem enabled="true" level="10" quality="0" gemId="Metadata/Items/Gems/SkillGemSummonBeast" '
             f'variantId="SummonBeast" nameSpec="Companion: Hungry Wolf" skillMinion="{wolf}"/></Skill></SkillSet>'),
        )
        assert (result["after"]["main_skill"], result["after"]["minion"]["name"]) == ("Companion: Hungry Wolf", "Hungry Wolf")
        assert result["after"]["stats"]["MinionDPS"] == pytest.approx(by_hand["MinionDPS"]) and by_hand["MinionDPS"] > 0

    def test_nothing_is_left_behind(self, engine):
        before = self._run(engine)["saved"]["stats"]
        self._run(engine, {"main_skill": "Fireball"}, {"mods": ["100% increased Spell Damage"]})
        assert engine.what_if(SPARK_BUILD, {}, {"mods": ["100% increased Spell Damage", "makes tea"]}) is None
        assert self._run(engine)["saved"]["stats"] == before


# -- one support gem swapped with a button: the same calculation, no AI -------------------------------------
@pytest.fixture
def swap(monkeypatch):
    """Ask the app's endpoint; ``swap.answers`` maps the measured skill (None: as saved) to PoB2's answer."""
    monkeypatch.setattr(main_mod, "_session_build_xml", lambda _session_id: "<x/>")
    monkeypatch.setattr(pob_engine, "available", lambda: True)
    monkeypatch.setattr(pob_engine, "last_error", "PoB2 has no gem 'New'.")
    monkeypatch.setattr(pob_engine, "what_if", lambda _xml, setup, changes: (
        ask.changes.append(changes["gems"]), ask.answers.get(setup.get("main_skill")))[1])

    def ask():
        body = {"session_id": "s", "skill": "Spark", "old": "Old", "new": "New"}
        return TestClient(main_mod.app).post("/api/what-if/support", json=body)

    ask.answers, ask.changes = {}, []
    return ask


def _answer(before: dict, after: dict, **more) -> dict:
    return {"saved": before, "before": before, "after": after, "changes": [], "setup": [], "warnings": [], "config": [], **more}


def test_the_swap_button_measures_the_skill_of_the_gem(swap):
    swap.answers["Spark"] = _answer(_side(100, FullDPS=900), _side(150, FullDPS=950, FireResist=60))
    result = swap().json()
    assert swap.changes == [[{"skill": "Spark", "remove": "Old", "add": "New"}]]
    assert (result["dps_of"], result["dps_before"], result["dps_after"], result["dps_pct"]) == ("Spark", 100, 150, 50.0)
    assert result["breaks"] == ["Fire Resistance falls from 75% to 60%."]
    assert "how_to_report" not in result


def test_the_swap_button_shows_the_main_skill_for_a_skill_without_damage(swap):
    swap.answers["Spark"] = _answer(_side(0), _side(0))
    swap.answers[None] = _answer(_side(100, skill="Fireball"), _side(110, skill="Fireball"))
    result = swap().json()
    assert (result["dps_of"], result["dps_pct"]) == ("Fireball", 10.0)


def test_the_swap_button_gets_no_command_meant_for_the_ai(swap, monkeypatch):
    row = {"label": "Freeze Buildup", "before": 1.0, "after": 0.0, "percent": False, "better": False}
    monkeypatch.setattr(pob_try, "_changes", lambda *_args: [row])
    swap.answers["Spark"] = _answer(_side(100), _side(150), config=["conditionEnemyFrozen = true"])
    assert swap().json()["warnings"] == [
        "Freeze Buildup falls to 0, but the Config still counts conditionEnemyFrozen. Unless another skill keeps it up, "
        "the real number is lower."
    ]


def test_a_refused_swap_says_why(swap):
    response = swap()
    assert (response.status_code, response.json()["detail"]) == (422, "PoB2 has no gem 'New'.")


def test_the_supports_of_a_skill_are_listed_by_name(monkeypatch):
    from app import pob_gems

    def search(_name, for_skill, *_rest):
        if for_skill != "Spark":
            return {"error": "No skill gem"}
        return {"gems": [{"name": "Zeal", "effects": ["a"]}, {"name": "Arc Focus"}]}

    monkeypatch.setattr(pob_gems, "search_gems", search)
    client = TestClient(main_mod.app)
    found = client.get("/api/gems/supports", params={"skill": "Spark"}).json()["supports"]
    assert [(gem["name"], gem["effects"]) for gem in found] == [("Arc Focus", []), ("Zeal", ["a"])]
    assert client.get("/api/gems/supports", params={"skill": "Default Attack"}).status_code == 404


# -- one passive taken or refunded with a button on the tree ------------------------------------------------
@pytest.mark.parametrize(("refund", "asked_for"), [
    (False, {"add": ["28992"], "remove": []}),
    (True, {"add": [], "remove": ["28992"]}),
])
def test_the_passive_button_asks_pob2_and_says_the_points(monkeypatch, refund, asked_for):
    seen = []
    answer = _answer(_side(100), _side(110), passive_points=5)
    monkeypatch.setattr(main_mod, "_session_build_xml", lambda _session_id: "<x/>")
    monkeypatch.setattr(pob_engine, "available", lambda: True)
    monkeypatch.setattr(pob_engine, "what_if", lambda _xml, setup, changes: (seen.append((setup, changes["passives"])), answer)[1])
    body = {"session_id": "s", "passive_id": "28992", "refund": refund}
    result = TestClient(main_mod.app).post("/api/what-if/passive", json=body).json()
    assert seen == [({}, asked_for)]
    assert (result["points"], result["dps_of"], result["dps_pct"]) == (5, "Spark", 10.0)
    assert "how_to_report" not in result


def test_a_refused_passive_says_why(monkeypatch):
    monkeypatch.setattr(main_mod, "_session_build_xml", lambda _session_id: "<x/>")
    monkeypatch.setattr(pob_engine, "available", lambda: True)
    monkeypatch.setattr(pob_engine, "last_error", "PoB2 cannot connect the passive 'X' to this tree.")
    monkeypatch.setattr(pob_engine, "what_if", lambda *_args: None)
    post = TestClient(main_mod.app).post
    response = post("/api/what-if/passive", json={"session_id": "s", "passive_id": "1"})
    assert (response.status_code, response.json()["detail"]) == (422, "PoB2 cannot connect the passive 'X' to this tree.")
    assert post("/api/what-if/passive", json={"session_id": "s", "passive_id": "set 2: 1"}).status_code == 422
