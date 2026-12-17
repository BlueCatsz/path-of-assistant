from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.item_compare import character_impact_from_pob, compare_item_against_build
from app.pob_engine import PobEngine, find_pob2_install
from app.pob_parser import cache_build_xml, read_build_xml
from tests.test_overlay import SAMPLE_BOW_NEW, SAMPLE_RING_NEW, _mock_loaded_build


def _pob_result(before: float, after: float, slot: str = "Weapon 1", **extra_after) -> dict:
    base = {"CombinedDPS": before, "Life": 400, "TotalEHP": 450, "FireResist": 26, "LightningResist": 16}
    new = {"CombinedDPS": after, "Life": 400, "TotalEHP": 480, "FireResist": 26, "LightningResist": 44}
    new.update(extra_after)
    return {
        "ok": True,
        "dps_stat": "CombinedDPS",
        "base": base,
        "slots": [{"slot": slot, "equipped": "Gale Volley", "stats": new}],
    }


def test_character_impact_picks_matched_slot_and_reports_deltas():
    calc = {
        "ok": True,
        "dps_stat": "CombinedDPS",
        "base": {"CombinedDPS": 100.0, "Life": 400},
        "slots": [
            {"slot": "Ring 1", "stats": {"CombinedDPS": 110.0, "Life": 400}},
            {"slot": "Ring 2", "stats": {"CombinedDPS": 90.0, "Life": 430}},
        ],
    }
    impact = character_impact_from_pob(calc, "rightRing")
    assert impact["pob_slot"] == "Ring 2"
    assert impact["dps_before"] == 100.0
    assert impact["dps_after"] == 90.0
    assert impact["dps_pct"] == -10.0
    assert impact["life_after"] == 430
    assert character_impact_from_pob({"ok": False}, "mainHand") is None
    assert character_impact_from_pob(None, "mainHand") is None


def test_pob2_character_dps_drives_the_verdict():
    build = _mock_loaded_build()
    # Weapon DPS goes up a lot, but PoB2 says the character loses DPS -> downgrade
    res = compare_item_against_build(SAMPLE_BOW_NEW, loaded_build=build, pob_calc=_pob_result(182.0, 150.0))
    assert res["deltas"]["dps"]["pct"] > 50
    assert res["deltas"]["character"]["dps_pct"] == pytest.approx(-17.6, abs=0.1)
    assert res["verdict"] == "downgrade"
    assert "Character DPS (PoB2)" in res["summary"]
    assert "Weapon DPS" in res["summary"]
    assert res["deltas"]["character"]["resistances"]["lightning"] == {"before": 16, "after": 44}


def test_pob2_zero_dps_warns_that_the_skill_cannot_use_the_item():
    build = _mock_loaded_build()
    res = compare_item_against_build(SAMPLE_BOW_NEW, loaded_build=build, pob_calc=_pob_result(182.0, 0.0))
    assert res["verdict"] == "downgrade"
    assert res["warnings"][0].startswith("Your main skill cannot use this item")


def test_small_pob2_dps_change_ignores_weapon_dps_for_the_verdict():
    build = _mock_loaded_build()
    res = compare_item_against_build(SAMPLE_BOW_NEW, loaded_build=build, pob_calc=_pob_result(100.0, 101.0))
    # +1% character DPS is under the threshold, so the big weapon DPS jump must not call it an upgrade
    # on its own; the defensive heuristic (+110 life on the sample bow) decides instead.
    assert res["deltas"]["character"]["dps_pct"] == 1.0
    assert "+1.0% Character DPS (PoB2)" in res["summary"]
    assert res["verdict"] == "upgrade"
    res_ring = compare_item_against_build(
        SAMPLE_RING_NEW, loaded_build=build, slot_override="rightRing",
        pob_calc=_pob_result(100.0, 100.0, slot="Ring 2"),
    )
    assert res_ring["deltas"]["character"]["pob_slot"] == "Ring 2"


def test_without_pob2_the_weapon_dps_verdict_is_unchanged():
    res = compare_item_against_build(SAMPLE_BOW_NEW, loaded_build=_mock_loaded_build())
    assert "character" not in res["deltas"]
    assert res["verdict"] == "upgrade"


def test_build_xml_is_cached_and_read_back(tmp_path: Path):
    xml = "<PathOfBuilding2><Build level=\"1\"/></PathOfBuilding2>"
    path = cache_build_xml(xml, cache_dir=tmp_path)
    assert path and Path(path).read_text(encoding="utf-8") == xml
    assert cache_build_xml(xml, cache_dir=tmp_path) == path  # same content, same file
    assert read_build_xml({"pob_xml_path": path}) == xml
    # Pre-snapshot imports fall back to the PoB2 save only while it is still the same build
    local = tmp_path / "okcu.xml"
    saved = (
        '<PathOfBuilding2><Build level="19">'
        '<PlayerStat stat="CombinedDPS" value="182.07"/><PlayerStat stat="Life" value="403"/>'
        "</Build></PathOfBuilding2>"
    )
    local.write_text(saved, encoding="utf-8")
    same = {"local_file": str(local), "pob_stats": {"offence": {"dps": 182.07}, "defence": {"life": 403}}}
    assert read_build_xml(same) == saved
    resaved = {"local_file": str(local), "pob_stats": {"offence": {"dps": 70.6}, "defence": {"life": 378}}}
    assert read_build_xml(resaved) is None
    assert read_build_xml({"pob_xml_path": str(tmp_path / "missing.xml")}) is None
    assert read_build_xml(None) is None


def test_compare_endpoint_uses_pob2_engine_result(monkeypatch, tmp_path: Path):
    build = _mock_loaded_build()
    xml_file = tmp_path / "build.xml"
    xml_file.write_text("<PathOfBuilding2/>", encoding="utf-8")
    build["pob_xml_path"] = str(xml_file)
    monkeypatch.setattr(main_mod, "_resolve_active_overlay_session", lambda _sid: {"id": "s1", "loaded_build": build})
    seen: dict = {}

    def fake_compare(build_xml: str, item_text: str):
        seen["xml"] = build_xml
        return _pob_result(182.0, 372.0)

    monkeypatch.setattr(main_mod.pob_engine, "compare_item", fake_compare)
    monkeypatch.setattr(main_mod.overlay_hub, "record_comparison", lambda *a, **k: None)
    client = TestClient(main_mod.app)
    r = client.post("/api/overlay/compare-item", json={"raw_text": SAMPLE_BOW_NEW})
    assert r.status_code == 200
    character = r.json()["comparison"]["deltas"]["character"]
    assert seen["xml"] == "<PathOfBuilding2/>"
    assert character["dps_before"] == 182.0 and character["dps_after"] == 372.0
    assert r.json()["comparison"]["verdict"] == "upgrade"


@pytest.mark.skipif(find_pob2_install() is None, reason="Path of Building 2 is not installed")
def test_real_pob2_install_equips_an_item():
    engine = PobEngine()
    try:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<PathOfBuilding2>'
            '<Build level="20" className="Ranger" ascendClassName="None" targetVersion="0_1" mainSocketGroup="1"/>'
            "<Items/><Skills/><Tree/><Config/></PathOfBuilding2>"
        )
        result = engine.compare_item(xml, SAMPLE_BOW_NEW)
        assert result is not None and result["ok"] is True
        assert result["item"].startswith("Storm Song")
        assert any(s["slot"] == "Weapon 1" for s in result["slots"])
        assert "Life" in result["base"]
    finally:
        engine.shutdown()


def test_local_import_snapshots_the_xml(monkeypatch, tmp_path: Path):
    import asyncio

    import app.pob_parser as pp

    save = tmp_path / "okcu.xml"
    save.write_text(
        '<PathOfBuilding2><Build level="19" className="Ranger"/><Items/><Skills/><Tree/></PathOfBuilding2>',
        encoding="utf-8",
    )
    monkeypatch.setattr(pp, "BUILD_XML_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(pp, "find_local_pob2_builds", lambda: [{"name": "okcu", "path": str(save)}])

    async def _no_icons(_parsed):
        return None

    monkeypatch.setattr(pp, "_enrich_pob_icons", _no_icons)
    parsed = asyncio.run(pp.import_local_pob2_xml())
    snapshot = Path(parsed["pob_xml_path"])
    assert snapshot.parent == tmp_path / "cache"
    # Re-saving the PoB2 file later must not change what this import calculates against
    save.write_text("<PathOfBuilding2><Build level=\"40\"/></PathOfBuilding2>", encoding="utf-8")
    assert 'level="19"' in read_build_xml(parsed)


def test_pob2_install_dir_from_settings(monkeypatch, tmp_path: Path):
    import sys

    import app.pob_engine as engine_mod

    for name in ("lua51.dll", "Launch.lua"):
        (tmp_path / name).write_text("", encoding="utf-8")
    (tmp_path / "Modules").mkdir()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(engine_mod, "_configured_install_dir", lambda: str(tmp_path))
    assert engine_mod.find_pob2_install() == tmp_path


def test_engine_backs_off_after_repeated_failures(monkeypatch, tmp_path: Path):
    import app.pob_engine as engine_mod

    engine = PobEngine()
    monkeypatch.setattr(engine_mod, "find_pob2_install", lambda: tmp_path)
    calls = {"n": 0}

    def broken_start():
        calls["n"] += 1
        raise engine_mod.PobEngineError("PoB2 worker exited")

    monkeypatch.setattr(engine, "_ensure_started", broken_start)
    assert engine.compare_item("<xml/>", "item") is None
    assert calls["n"] == 2  # one retry, then give up
    assert engine.available() is False
    # While backed off, Ctrl+C compares skip PoB2 immediately instead of waiting on a boot
    assert engine.compare_item("<xml/>", "item") is None
    assert calls["n"] == 2


TURKISH_BOW = "Eşya Sınıfı: Yaylar\nNadirlik: Nadir\nTest Yay\n--------\nEşya Seviyesi: 80\n"


def test_non_english_item_is_answered_now_and_translated_in_background(monkeypatch, tmp_path: Path):
    build = _mock_loaded_build()
    xml_file = tmp_path / "build.xml"
    xml_file.write_text("<PathOfBuilding2/>", encoding="utf-8")
    build["pob_xml_path"] = str(xml_file)
    monkeypatch.setattr(main_mod, "_resolve_active_overlay_session", lambda _sid: {"id": "s1", "loaded_build": build})
    pob_calls: list[str] = []
    monkeypatch.setattr(main_mod.pob_engine, "compare_item", lambda xml, text: pob_calls.append(text))
    scheduled: list = []

    def fake_create_task(coro):
        scheduled.append(coro)
        coro.close()
        return type("T", (), {"add_done_callback": lambda self, cb: None})()

    monkeypatch.setattr(main_mod.asyncio, "create_task", fake_create_task)
    monkeypatch.setattr(main_mod.overlay_hub, "record_comparison", lambda *a, **k: None)
    client = TestClient(main_mod.app)
    r = client.post("/api/overlay/compare-item", json={"raw_text": SAMPLE_BOW_NEW.replace("Item Class:", "Eşya Sınıfı:", 1)})
    assert r.status_code == 200
    assert r.json()["comparison"]["character_pending"] is True
    assert pob_calls == []  # PoB2 never sees the untranslated text
    assert len(scheduled) == 1


def test_background_translation_updates_the_card_with_pob2_dps(monkeypatch):
    import asyncio

    build = _mock_loaded_build()
    raw = SAMPLE_BOW_NEW.replace("Item Class:", "Eşya Sınıfı:", 1)

    async def fake_translate(text):
        return {"ok": True, "text": SAMPLE_BOW_NEW, "cached": False}

    seen: dict = {}
    monkeypatch.setattr(main_mod, "translate_item_to_english", fake_translate)
    monkeypatch.setattr(
        main_mod.pob_engine,
        "compare_item",
        lambda xml, text: seen.setdefault("text", text) and {**_pob_result(182.0, 372.0), "unsupported": ["odd line"]},
    )
    published: list = []
    monkeypatch.setattr(main_mod.overlay_hub, "latest_comparison_raw", raw)
    monkeypatch.setattr(main_mod.overlay_hub, "record_comparison", lambda *a, **k: published.append((a, k)))
    req = main_mod.OverlayCompareRequest(raw_text=raw)
    asyncio.run(main_mod._overlay_translated_character_dps(req, build, "<PathOfBuilding2/>", raw))

    assert seen["text"] == SAMPLE_BOW_NEW
    (args, kwargs), = published
    character = args[1]["deltas"]["character"]
    assert kwargs["update"] is True
    assert character["translated"] is True and character["dps_after"] == 372.0
    assert character["unsupported"] == ["odd line"]


def test_background_translation_failure_adds_a_note_and_skips_stale_items(monkeypatch):
    import asyncio

    build = _mock_loaded_build()
    raw = SAMPLE_BOW_NEW.replace("Item Class:", "Eşya Sınıfı:", 1)

    async def failing_translate(text):
        return {"ok": False, "error": "Translation failed the checks: the numbers changed."}

    monkeypatch.setattr(main_mod, "translate_item_to_english", failing_translate)
    published: list = []
    monkeypatch.setattr(main_mod.overlay_hub, "record_comparison", lambda *a, **k: published.append(a[1]))
    req = main_mod.OverlayCompareRequest(raw_text=raw)

    monkeypatch.setattr(main_mod.overlay_hub, "latest_comparison_raw", raw)
    asyncio.run(main_mod._overlay_translated_character_dps(req, build, "<x/>", raw))
    assert "character" not in published[0]["deltas"]
    assert any("numbers changed" in w for w in published[0]["warnings"])

    published.clear()
    monkeypatch.setattr(main_mod.overlay_hub, "latest_comparison_raw", "another item")
    asyncio.run(main_mod._overlay_translated_character_dps(req, build, "<x/>", raw))
    assert published == []


def test_item_the_game_table_knows_gets_character_dps_at_once(monkeypatch, tmp_path: Path):
    build = _mock_loaded_build()
    xml_file = tmp_path / "build.xml"
    xml_file.write_text("<PathOfBuilding2/>", encoding="utf-8")
    build["pob_xml_path"] = str(xml_file)
    monkeypatch.setattr(main_mod, "_resolve_active_overlay_session", lambda _sid: {"id": "s1", "loaded_build": build})
    monkeypatch.setattr(
        main_mod, "translate_item_offline", lambda text: {"ok": True, "text": SAMPLE_BOW_NEW, "source": "game data"}
    )
    pob_calls: list[str] = []

    def fake_compare(xml, text):
        pob_calls.append(text)
        return _pob_result(182.0, 372.0)

    monkeypatch.setattr(main_mod.pob_engine, "compare_item", fake_compare)
    monkeypatch.setattr(main_mod.asyncio, "create_task", lambda coro: pytest.fail("no background task expected"))
    monkeypatch.setattr(main_mod.overlay_hub, "record_comparison", lambda *a, **k: None)
    client = TestClient(main_mod.app)
    r = client.post("/api/overlay/compare-item", json={"raw_text": SAMPLE_BOW_NEW.replace("Item Class:", "Eşya Sınıfı:", 1)})
    comparison = r.json()["comparison"]
    assert pob_calls == [SAMPLE_BOW_NEW]
    assert "character_pending" not in comparison
    assert comparison["deltas"]["character"]["translated"] is True
    assert comparison["deltas"]["character"]["dps_after"] == 372.0
