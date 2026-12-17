from __future__ import annotations

import asyncio

import pytest

from app import item_translate
from app.item_translate import (
    clean_reply,
    is_english_item,
    item_numbers,
    strip_advanced_headers,
    translate_item_to_english,
    validate_translation,
)

TURKISH_HELM = """Eşya Sınıfı: Başlık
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
Yıldırım Direncine %+7(6-10)
"""

ENGLISH_HELM = """Item Class: Helmets
Rarity: Rare
Zebella Sunshade
Soldier Greathelm
--------
Armour: 154 (augmented)
--------
Requires: Level 12, 19 Str
--------
Item Level: 19
--------
+52(28-56) to Armour
17(15-26)% increased Armour
+7(6-10)% to Lightning Resistance"""


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(item_translate, "CACHE_PATH", tmp_path / "item_translations.json")
    monkeypatch.setattr(item_translate, "_cache", None)


@pytest.fixture
def no_game_table(monkeypatch):
    """Make the game text table miss, so the LLM path runs."""
    monkeypatch.setattr(item_translate, "translate_item_offline", lambda text, language="turkish": {"ok": False})


def _runner(reply: str | None, calls: list[str] | None = None):
    async def run(prompt: str, timeout: int) -> str | None:
        if calls is not None:
            calls.append(prompt)
        return reply

    return run


def test_detects_english_and_strips_tier_lines():
    assert is_english_item(ENGLISH_HELM) is True
    assert is_english_item(TURKISH_HELM) is False
    stripped = strip_advanced_headers(TURKISH_HELM)
    assert "Kademe" not in stripped and "Zırha +52(28-56)" in stripped


def test_numbers_ignore_decimal_comma_and_order():
    assert item_numbers("Saniye Başına Saldırı: 1,50") == item_numbers("Attacks per Second: 1.50")
    assert item_numbers("%17 artış, +52") == item_numbers("+52 and 17% increased")


def test_validation_accepts_faithful_translation():
    source = strip_advanced_headers(TURKISH_HELM)
    assert validate_translation(source, ENGLISH_HELM) == []


def test_validation_rejects_changed_numbers_and_structure():
    source = strip_advanced_headers(TURKISH_HELM)
    wrong_number = ENGLISH_HELM.replace("+52(28-56)", "+62(28-56)")
    problems = validate_translation(source, wrong_number)
    assert any("missing 52" in p and "added 62" in p for p in problems)
    merged_sections = ENGLISH_HELM.replace("--------\nItem Level", "Item Level")
    assert any("sections" in p for p in validate_translation(source, merged_sections))
    assert validate_translation(source, "Sure! Here is the item.") != []


def test_clean_reply_drops_fences_and_chatter():
    reply = "Here you go:\n```text\n" + ENGLISH_HELM + "\n```\n"
    assert clean_reply(reply) == ENGLISH_HELM


def test_translate_uses_cli_once_then_cache(no_game_table):
    calls: list[str] = []
    first = asyncio.run(translate_item_to_english(TURKISH_HELM, runner=_runner(ENGLISH_HELM, calls)))
    assert first == {"ok": True, "text": ENGLISH_HELM, "cached": False}
    assert "Kademe" not in calls[0]  # tier lines never reach the CLI
    second = asyncio.run(translate_item_to_english(TURKISH_HELM, runner=_runner(None, calls)))
    assert second["ok"] is True and second["cached"] is True
    assert len(calls) == 1


def test_translate_rejects_bad_reply_and_skips_english(no_game_table):
    bad = asyncio.run(
        translate_item_to_english(TURKISH_HELM, runner=_runner(ENGLISH_HELM.replace("154", "145")))
    )
    assert bad["ok"] is False and "numbers changed" in bad["error"]
    none = asyncio.run(translate_item_to_english(TURKISH_HELM, runner=_runner(None)))
    assert none["ok"] is False
    calls: list[str] = []
    english = asyncio.run(translate_item_to_english(ENGLISH_HELM, runner=_runner("x", calls)))
    assert english["ok"] is True and calls == []


ENGLISH_BOW = """Item Class: Bows
Rarity: Rare
Sulphur Glint
Dualstring Bow
--------
Physical Damage: 24-43 (augmented)
Fire Damage: 9-18 (fire)
Critical Hit Chance: 5.00%
Attacks per Second: 1.29 (augmented)
--------
Requires: Level 28, 52 Dex
--------
Item Level: 28
--------
Adds 5(4-6) to 8(7-11) Physical Damage
+75(61-84) to Accuracy Rating
Adds 9(7-11) to 18(13-19) Fire Damage
12(11-13)% increased Attack Speed"""


def test_weapon_base_that_fits_the_shown_damage_passes():
    from app.item_translate import verify_weapon_base

    assert verify_weapon_base(ENGLISH_BOW) == (ENGLISH_BOW, None, None)


def test_wrong_weapon_base_is_corrected_from_the_shown_damage():
    # 'Çift Kirişli Yay' was once translated as Gemini Bow (39-72 base): only Dualstring Bow fits 24-43.
    from app.item_translate import verify_weapon_base

    text, note, problem = verify_weapon_base(ENGLISH_BOW.replace("Dualstring Bow", "Gemini Bow"))
    assert problem is None
    assert "Dualstring Bow" in text and "Gemini Bow" not in text
    assert "Gemini Bow" in note


def test_weapon_whose_damage_fits_no_base_is_rejected():
    from app.item_translate import verify_weapon_base

    _text, _note, problem = verify_weapon_base(ENGLISH_BOW.replace("24-43", "124-143"))
    assert problem and "does not match" in problem


def test_non_weapons_skip_the_base_check():
    from app.item_translate import verify_weapon_base

    assert verify_weapon_base(ENGLISH_HELM) == (ENGLISH_HELM, None, None)


TURKISH_BOW = """Eşya Sınıfı: Yay
Nadirlik: Nadir
Kükürt Esinti
Çift Kirişli Yay
--------
Fiziksel Hasar: 24-43 (augmented)
Ateş Hasarı: 9-18 (fire)
Kritik Vuruş Şansı: 5.00%
Saniye Başına Saldırı: 1.29 (augmented)
--------
Gerektirdiği: Seviye 28, 52 Çvk
--------
Eşya Seviyesi: 28
--------
Adds 5(4-6) to 8(7-11) Physical Damage
İsabet oranına +75(61-84)
Adds 9(7-11) to 18(13-19) Fire Damage
Saldırı hızında %12(11-13) artış
"""


def test_game_table_translates_real_turkish_items_without_the_cli():
    from app.item_translate import translate_item_offline

    helm = translate_item_offline(TURKISH_HELM)
    assert helm["ok"] is True and helm["source"] == "game data"
    assert helm["text"] == ENGLISH_HELM.replace("Zebella Sunshade", "Zebella Güneşlik")
    bow = translate_item_offline(TURKISH_BOW)
    assert bow["ok"] is True
    assert bow["text"] == ENGLISH_BOW.replace("Sulphur Glint", "Kükürt Esinti")

    calls: list[str] = []
    out = asyncio.run(translate_item_to_english(TURKISH_BOW, runner=_runner("x", calls)))
    assert out["ok"] is True and out["source"] == "game data" and calls == []


def test_game_table_reports_lines_it_does_not_know():
    from app.item_translate import translate_item_offline

    out = translate_item_offline(TURKISH_HELM + "Tamamen uydurma bir satır\n")
    assert out["ok"] is False and out["unknown"] == ["Tamamen uydurma bir satır"]


def test_game_table_unit_templates():
    from app.item_text_table import ItemTextTable

    table = ItemTextTable({
        "stats": [["Maksimum cana {0:+d}", "{0:+d} to maximum Life"],
                  ["{0} ile {1} arası Ateş Hasarı ekler", "Adds {0} to {1} Fire Damage"]],
        "english_only_stats": ["Adds {0} to {1} Physical Damage"],
        "item_classes": {"Yüzük": "Rings"},
        "base_types": {"Altın Yüzük": "Gold Ring"},
        "labels": {"Eşya Sınıfı": "Item Class", "Nadirlik": "Rarity", "Büyülü": "Magic"},
    })
    assert table.mod_line("Maksimum cana +85(80-89)") == "+85(80-89) to maximum Life"
    assert table.mod_line("3 ile 7 arası Ateş Hasarı ekler") == "Adds 3 to 7 Fire Damage"
    assert table.mod_line("Adds 1 to 4 Physical Damage") == "Adds 1 to 4 Physical Damage"
    assert table.mod_line("Maksimum mana +20") is None
    text, unknown = table.translate("Eşya Sınıfı: Yüzük\nNadirlik: Büyülü\nParlak Altın Yüzük\n--------\nMaksimum cana +20")
    assert unknown == []
    assert text == "Item Class: Rings\nRarity: Magic\nParlak Gold Ring\n--------\n+20 to maximum Life"
