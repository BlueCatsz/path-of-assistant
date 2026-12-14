from app.item_parser import is_poe_item_text, parse_poe2_items

SAMPLE_BOW = """Item Class: Bows
Rarity: Rare
Storm Song
Dualstring Bow
--------
Quality: +20% (augmented)
Physical Damage: 80-160 (augmented)
Lightning Damage: 10-90 (augmented)
Critical Hit Chance: 6.50%
Attacks per Second: 1.50 (augmented)
--------
Requirements:
Level: 62
Dex: 148
--------
Sockets: S S
--------
Item Level: 75
--------
Bow Attacks fire an additional Arrow (implicit)
--------
112% increased Physical Damage
Adds 10 to 90 Lightning Damage
25% increased Attack Speed
+28% to Lightning Resistance
"""


def test_detects_poe_item_text():
    assert is_poe_item_text(SAMPLE_BOW) is True
    assert is_poe_item_text("What is the best Deadeye bow build?") is False


def test_parses_bow_dps_deterministically():
    items = parse_poe2_items(SAMPLE_BOW)
    assert len(items) == 1
    bow = items[0]

    assert bow["item_class"] == "Bows"
    assert bow["rarity"] == "Rare"
    assert bow["name"] == "Storm Song"
    assert bow["base_type"] == "Dualstring Bow"
    assert bow["quality"] == 20
    assert bow["item_level"] == 75

    # Physical avg = (80 + 160) / 2 = 120 * 1.5 = 180.0
    # Elemental avg = (10 + 90) / 2 = 50 * 1.5 = 75.0
    # Total DPS = 255.0
    assert bow["dps"]["physical_dps"] == 180.0
    assert bow["dps"]["elemental_dps"] == 75.0
    assert bow["dps"]["total_dps"] == 255.0
    assert bow["dps"]["critical_hit_chance_pct"] == 6.5
    assert bow["resistances"]["lightning"] == 28


SAMPLE_TURKISH_HELM = """Eşya Sınıfı: Başlık
Nadirlik: Nadir
Zebella Güneşlik
Asker Büyük Miğferi
--------
Zırh: 154 (augmented)
--------
Gerektirdiği: Seviye 12, 19 Kuv
--------
Eşya Seviyesi: 19
--------
{ Ön Ek Değiştirici "Çivili" (Kademe: 7) — Zırh }
Zırha +52(28-56)
{ Ön Ek Değiştirici "Pekiştirilmiş" (Kademe: 7) — Zırh }
%17(15-26) zırh artışı
{ Son Ek Değiştirici "Bulut" (Kademe: 8) — Elemental, Yıldırım, Direnç }
Yıldırım Direncine %+7(6-10)
{ Son Ek Değiştirici "Parlaklık" (Kademe: 3) — Saldırı }
İsabet oranına +17(10-20)
%5 ışık yarıçapı artışı
"""


def test_parses_turkish_poe2_item():
    assert is_poe_item_text(SAMPLE_TURKISH_HELM) is True
    items = parse_poe2_items(SAMPLE_TURKISH_HELM)
    assert len(items) == 1
    helm = items[0]
    assert helm["item_class"] == "Başlık"
    assert helm["rarity"] == "Rare"
    assert helm["name"] == "Zebella Güneşlik"
    assert helm["base_type"] == "Asker Büyük Miğferi"
    assert helm["item_level"] == 19
    assert helm["defences"]["armour"] == 154.0
    assert helm["resistances"]["lightning"] == 7
    assert len(helm["mods"]) == 5
