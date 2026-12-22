"""Tests verifying lossless token compaction and KV/prompt-cache stability."""

from __future__ import annotations

import hashlib
from pathlib import Path

from app import agent, pob_details, pob_parser
from app.config import Settings
from app.tools import trade_price


def _build_realistic_fixture(tmp_path: Path) -> tuple[dict, str]:
    stat_pairs = [
        ("FullDPS", "0"),
        ("CombinedDPS", "185420.5"),
        ("TotalDPS", "185420.5"),
        ("AverageDamage", "41204.6"),
        ("Speed", "4.5"),
        ("CritChance", "38.4"),
        ("CritMultiplier", "2.65"),
        ("HitChance", "100"),
        ("Life", "2450"),
        ("EnergyShield", "1120"),
        ("Mana", "680"),
        ("Spirit", "160"),
        ("Armour", "820"),
        ("Evasion", "9450"),
        ("BlockChance", "0"),
        ("TotalEHP", "21850"),
        ("FireResist", "75"),
        ("FireResistOverCap", "28"),
        ("ColdResist", "75"),
        ("ColdResistOverCap", "19"),
        ("LightningResist", "75"),
        ("LightningResistOverCap", "7"),
        ("ChaosResist", "34"),
        ("ChaosResistOverCap", "0"),
        ("Str", "68"),
        ("Dex", "245"),
        ("Int", "112"),
        ("LifeRegen", "48.2"),
        ("ManaRegen", "31.5"),
        ("FreezeThreshold", "1450"),
        ("StunThreshold", "2100"),
        ("BleedDPS", "0"),
        ("PoisonDPS", "0"),
        ("IgniteDPS", "0"),
        ("ImpaleDPS", "0"),
        ("MinionDPS", "0"),
        ("TotemDPS", "0"),
        ("TrapDPS", "0"),
        ("MineDPS", "0"),
        ("Ward", "0"),
        ("Rage", "0"),
    ]
    player_stats = "".join(f'<PlayerStat stat="{k}" value="{v}"/>' for k, v in stat_pairs)

    items_xml = []
    slots_xml = []
    for idx, sname in enumerate(
        ("Weapon 1", "Helmet", "Body Armour", "Gloves", "Boots", "Belt", "Amulet", "Ring 1", "Ring 2"), 1
    ):
        items_xml.append(
            f"""<Item id="{idx}">
Rarity: RARE
Tempest Piece {idx}
Dualstring Bow
Unique ID: abcdef{idx:04d}
Item Level: 82
Quality: 20
Sockets: 2
Implicits: 1
+25 to Dexterity
+95 to maximum Life
+42% to Fire Resistance
+38% to Cold Resistance
</Item>"""
        )
        slots_xml.append(f'<Slot name="{sname}" itemId="{idx}"/>')

    for idx in range(16, 21):
        items_xml.append(
            f"""<Item id="{idx}">
Rarity: RARE
Old Stash Gear {idx}
Heavy Belt
Unique ID: old{idx:04d}
Item Level: 76
Quality: 10
Implicits: 1
+28 to Strength
+64 to maximum Life
+31% to Lightning Resistance
+19% to Chaos Resistance
</Item>"""
        )

    notes_text = (
        "Build Overview: Lightning Arrow Deadeye endgame crit mapping build.\n"
        "Cap Fire/Cold/Lightning at 75% (target 90% overcap for elemental weakness maps).\n"
        "Maintain at least 160 Spirit for Herald of Thunder + Wind Dancer.\n"
        + ("Progression note: farm Tier 15 Breach and Expedition maps.\n" * 60)
    )
    active_nodes = ",".join(str(1000 + i) for i in range(60))
    inactive_nodes = ",".join(str(2000 + i) for i in range(45))

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
  <Build level="92" className="Ranger" ascendClassName="Deadeye" mainSocketGroup="1">
    {player_stats}
    <Buffs buffList="Herald of Thunder, Wind Dancer"/>
  </Build>
  <Config activeConfigSet="1">
    <ConfigSet id="1" title="Default">
      <Input name="resistancePenalty" number="-60"/>
      <Input name="enemyLevel" number="82"/>
      <Input name="enemyIsBoss" string="Pinnacle"/>
      <Input name="useFrenzyCharges" boolean="true"/>
      <Placeholder name="enemySpeed" number="700"/>
      <Placeholder name="enemyDamageRollRange" number="70"/>
      <Placeholder name="enemyArmour" number="500"/>
      <Placeholder name="enemyEvasion" number="400"/>
      <CustomModifierBlock enabled="true">
+15% to Fire Resistance
20% increased Projectile Speed
      </CustomModifierBlock>
    </ConfigSet>
    <ConfigSet id="2" title="Mapping"/>
  </Config>
  <Items activeItemSet="1">
    {"".join(items_xml)}
    <ItemSet id="1" title="Endgame">{"".join(slots_xml)}</ItemSet>
    <ItemSet id="2" title="Campaign Leveling">
      <Slot name="Belt" itemId="17"/>
    </ItemSet>
  </Items>
  <Skills activeSkillSet="1">
    <SkillSet id="1" title="Endgame">
      <Skill enabled="true" mainActiveSkill="1">
        <Gem nameSpec="Lightning Arrow" level="20" quality="20" enabled="true"/>
        <Gem nameSpec="Martial Tempo" level="20" quality="0" enabled="true"/>
      </Skill>
      <Skill enabled="false">
        <Gem nameSpec="Voltaic Mark" level="19" quality="0" enabled="true"/>
      </Skill>
    </SkillSet>
    <SkillSet id="2" title="Boss Swap">
      <Skill enabled="true">
        <Gem nameSpec="Lightning Rod" level="20" quality="20" enabled="true"/>
      </Skill>
    </SkillSet>
  </Skills>
  <Tree activeSpec="1">
    <Spec title="Endgame Crit" nodes="{active_nodes}"/>
    <Spec title="Leveling Act 1-3" nodes="{inactive_nodes}"/>
  </Tree>
  <Import lastLeague="Dawn of the Hunt"/>
  <Notes>{notes_text}</Notes>
</PathOfBuilding2>"""

    bid = hashlib.sha1(b"compaction-fixture").hexdigest()
    xml_path = tmp_path / f"{bid}.xml"
    xml_path.write_text(xml, encoding="utf-8")
    parsed = pob_parser.parse_pob_xml(xml, source_url="https://pobb.in/example")
    parsed["pob_xml_path"] = str(xml_path)
    return parsed, bid


def test_compact_profile_reduces_tokens_with_zero_critical_loss(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(pob_parser, "BUILD_XML_CACHE_DIR", tmp_path)
    monkeypatch.delenv(trade_price.ENABLE_ENV, raising=False)
    monkeypatch.setattr(trade_price, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(trade_price, "SETTINGS_FILE", tmp_path / "no_settings.json")

    parsed, bid = _build_realistic_fixture(tmp_path)
    history = [{"role": "user", "content": "What should I upgrade next?"}]

    full_settings = Settings(_env_file=None, context_profile="full")
    compact_settings = Settings(_env_file=None, context_profile="compact")

    monkeypatch.setattr(agent, "get_settings", lambda: full_settings)
    sys_full = agent._build_system_prompt("wiki_only", "agy")
    build_full = agent._format_compact_build(parsed)
    fresh_full = agent._build_fresh_prompt(history, "wiki_only", loaded_build=parsed, provider="agy")
    hash_full = agent._compute_context_hash(None, parsed, "wiki_only")

    monkeypatch.setattr(agent, "get_settings", lambda: compact_settings)
    sys_compact = agent._build_system_prompt("wiki_only", "agy")
    build_compact = agent._format_compact_build(parsed)
    fresh_compact = agent._build_fresh_prompt(history, "wiki_only", loaded_build=parsed, provider="agy")
    hash_compact = agent._compute_context_hash(None, parsed, "wiki_only")

    assert len(sys_compact) < len(sys_full)
    assert len(build_compact) < len(build_full)
    assert len(fresh_compact) < len(fresh_full)
    assert hash_full != hash_compact

    # Expect meaningful reduction on realistic build fixtures while keeping zero critical loss
    savings_pct = (1 - len(fresh_compact) / len(fresh_full)) * 100
    assert savings_pct >= 25.0, f"Expected >=25% savings, got {savings_pct:.1f}%"

    # Strict zero-loss fidelity checks for critical mechanics & build data
    for must_keep in (
        "185,420.5",
        "Life: 2,450",
        "ES: 1,120",
        "Mana: 680",
        "Spirit: 160",
        "Fire: 75% (+28% overcap)",
        "Cold: 75% (+19% overcap)",
        "Lightning: 75% (+7% overcap)",
        "Chaos: 34%",
        "Str: 68",
        "Dex: 245",
        "Int: 112",
        "LifeRegen=48.2",
        "ManaRegen=31.5",
        "FreezeThreshold=1450",
        "StunThreshold=2100",
        "Herald of Thunder, Wind Dancer",
        "useFrenzyCharges=true",
        "+15% to Fire Resistance",
        "20% increased Projectile Speed",
        "Lightning Arrow",
        "Martial Tempo",
        "Voltaic Mark",
        "Tempest Piece 1",
        "Item Level: 82",
        "Quality: 20",
        "Sockets: 2",
        "Dawn of the Hunt",
        bid,
        "### On-Demand PoB2 Sections",
        "Items: 5 unequipped",
        "Items: inactive set 'Campaign Leveling'",
        "Skills: inactive set 'Boss Swap'",
        "Tree: inactive spec 'Leveling Act 1-3' (45 nodes)",
        "Notes: full text",
    ):
        assert must_keep in build_compact, f"Missing critical detail: {must_keep!r}"

    # Noise / duplicated eager dumps removed from compact prompt
    assert "Zero: " not in build_compact
    assert "Old Stash Gear 16 (Rare)" not in build_compact
    assert "2000,2001,2002" not in build_compact
    assert "Life=2450" not in build_compact  # already verbatim in summary above


def test_dedupe_never_drops_stats_missing_from_summary():
    xml = """<PathOfBuilding2>
      <Build><PlayerStat stat="Life" value="2000"/><PlayerStat stat="Spirit" value="100"/><PlayerStat stat="FireResist" value="75"/></Build>
    </PathOfBuilding2>"""
    # Only Life is in summary_stats; Spirit and FireResist MUST remain in details!
    out = pob_details.build_details(
        xml,
        compact=True,
        summary_stats={"defence": {"life": 2000}},
    )
    assert "Life=2000" not in out
    assert "Spirit=100" in out
    assert "FireResist=75" in out


def test_compact_details_keep_the_numbers_of_a_gem_and_drop_its_prose():
    gem = {
        "name": "Crossbow Shot",
        "level": 20,
        "quality": 20,
        "description": "Fires a bolt from your crossbow dealing massive physical damage. " * 20,
        "effects": ["Deals 180% Attack Damage"],
    }
    skills = [{"main": True, "enabled": True, "stats": {"CombinedDPS": 12701.7, "ManaCost": 24}, "gems": [gem]}]
    full = pob_details.build_details("<PathOfBuilding2/>", skills)
    compact = pob_details.build_details("<PathOfBuilding2/>", skills, compact=True)
    for text in (full, compact):
        assert "CombinedDPS=12701.7" in text
        assert "Deals 180% Attack Damage" in text
    assert "Fires a bolt" in full
    assert "Fires a bolt" not in compact
    assert "prose descriptions for 1 gem slot(s)" in compact
    assert len(compact) < len(full) // 2


def test_system_prompt_prefix_is_cache_stable_across_turns(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(pob_parser, "BUILD_XML_CACHE_DIR", tmp_path)
    monkeypatch.delenv(trade_price.ENABLE_ENV, raising=False)
    monkeypatch.setattr(trade_price, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.setattr(trade_price, "SETTINGS_FILE", tmp_path / "no_settings.json")
    monkeypatch.setattr(agent, "get_settings", lambda: Settings(_env_file=None, context_profile="compact"))

    parsed, _ = _build_realistic_fixture(tmp_path)
    sys_prefix = agent._build_system_prompt("wiki_only", "agy")
    p1 = agent._build_fresh_prompt([{"role": "user", "content": "Question A"}], "wiki_only", loaded_build=parsed)
    p2 = agent._build_fresh_prompt([{"role": "user", "content": "Different Question B"}], "wiki_only", loaded_build=None)

    assert p1.startswith(sys_prefix)
    assert p2.startswith(sys_prefix)
    assert p1[: len(sys_prefix)] == p2[: len(sys_prefix)]


def test_default_context_profile_remains_full():
    assert Settings(_env_file=None).context_profile == "full"
