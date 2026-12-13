import base64
import zlib

from app.pob_parser import decode_pob_xml, parse_pob_xml

SAMPLE_POB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
  <Build level="78" className="Ranger" ascendClassName="Deadeye" />
  <Tree activeSpec="1">
    <Spec nodes="50459,4313,6789" />
  </Tree>
  <Skills activeSkillSet="1">
    <SkillSet id="1">
      <Skill enabled="true">
        <Gem nameSpec="Lightning Arrow" enabled="true" />
        <Gem nameSpec="Martial Tempo" gemId="SupportMartialTempo" enabled="true" />
        <Gem nameSpec="Primal Armament" gemId="SupportPrimalArmament" enabled="true" />
      </Skill>
    </SkillSet>
  </Skills>
  <Items activeItemSet="1">
    <Item id="1">
Rarity: RARE
Storm Song
Dualstring Bow
Item Level: 75
Physical Damage: 90-170
Attacks per Second: 1.50
Implicits: 1
Bow Attacks fire an additional Arrow
120% increased Physical Damage
+25% increased Attack Speed
    </Item>
    <ItemSet id="1">
      <Slot name="Weapon 1" itemId="1" />
    </ItemSet>
  </Items>
  <Notes>Early Endgame Deadeye</Notes>
</PathOfBuilding2>
"""


def test_pob_base64_zlib_decode_and_parse():
    compressed = zlib.compress(SAMPLE_POB_XML.encode("utf-8"))
    code = base64.urlsafe_b64encode(compressed).decode("ascii")

    xml_out = decode_pob_xml(code)
    parsed = parse_pob_xml(xml_out)

    assert parsed["class_name"] == "Ranger"
    assert parsed["ascendancy"] == "Deadeye"
    assert parsed["level"] == "78"
    assert "Deadeye" in parsed["title"]

    v0 = parsed["variants"][0]
    assert len(v0["items"]) == 1
    assert v0["items"][0]["slot"] == "mainHand"
    assert v0["items"][0]["name"] == "Storm Song"

    assert len(v0["skills"]) == 1
    assert v0["skills"][0]["name"] == "Lightning Arrow"
    assert len(v0["skills"][0]["supports"]) == 2
    assert v0["passives"]["total_selected"] == 3
