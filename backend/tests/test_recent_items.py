"""The overlay's list of recently compared items: kept in memory, compared again when it is opened."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.overlay_state import MAX_RECENT_ITEMS, OverlayHub
from tests.test_overlay import SAMPLE_BOW_NEW, _mock_loaded_build

WEAK_BOW = "Item Class: Bows\nRarity: Rare\nWeak Bow\nDualstring Bow\n--------\nPhysical Damage: 5-9\nAttacks per Second: 1.10\n--------\nItem Level: 10"
BELT = "Item Class: Belts\nRarity: Rare\nNew Belt\nHeavy Belt\n--------\nItem Level: 80\n--------\n+90 to maximum Life"
CURRENCY = "Item Class: Stackable Currency\nRarity: Currency\nExalted Orb\n--------\nStack Size: 1/20"


@pytest.fixture
def recent(monkeypatch, tmp_path):
    hub = OverlayHub(prefs_path=tmp_path / "overlay_prefs.json")
    session = {"id": "s1", "loaded_build": _mock_loaded_build()}
    monkeypatch.setattr(main_mod, "overlay_hub", hub)
    monkeypatch.setattr(main_mod, "_resolve_active_overlay_session", lambda _sid: session)
    client = TestClient(main_mod.app)

    def names() -> list[str]:
        items = client.get("/api/overlay/recent-items").json()["items"]
        return [item["comparison"]["candidate"]["name"] for item in items]

    def compare(text: str) -> None:
        assert client.post("/api/overlay/compare-item", json={"raw_text": text}).status_code == 200

    return SimpleNamespace(hub=hub, session=session, client=client, names=names, compare=compare)


def test_the_items_come_by_slot_with_the_better_one_first(recent):
    for text in (BELT, WEAK_BOW, SAMPLE_BOW_NEW, WEAK_BOW):
        recent.compare(text)
    assert recent.names() == ["Storm Song", "Weak Bow", "New Belt"]


def test_opening_the_list_leaves_the_card_alone(recent):
    recent.compare(WEAK_BOW)
    recent.compare(BELT)
    shown = recent.hub.latest_comparison
    recent.names()
    assert recent.hub.latest_comparison is shown


def test_the_items_are_compared_with_the_build_as_it_is_now(recent):
    recent.compare(SAMPLE_BOW_NEW)
    before = recent.client.get("/api/overlay/recent-items").json()["items"][0]["comparison"]
    recent.session["loaded_build"]["variants"][0]["items"] = []
    after = recent.client.get("/api/overlay/recent-items").json()["items"][0]["comparison"]
    assert (before["verdict"], after["verdict"], after["equipped"]) == ("upgrade", "inspect", None)


def test_things_that_cannot_be_worn_are_not_kept(recent):
    recent.compare(CURRENCY)
    assert recent.names() == []


def test_only_the_newest_items_are_kept(recent):
    for number in range(MAX_RECENT_ITEMS + 3):
        recent.hub.record_comparison(f"item {number}", {"matched_slot": "belt"})
    recent.hub.record_comparison("item 5", {"matched_slot": "belt"})
    kept = list(recent.hub.recent_items)
    assert len(kept) == MAX_RECENT_ITEMS
    assert (kept[0], kept[-1]) == ("item 3", "item 5")


def test_a_translation_is_used_again_instead_of_asking_the_ai(recent, monkeypatch, tmp_path):
    foreign = BELT.replace("Item Class:", "Eşya Sınıfı:")
    recent.hub.record_comparison(foreign, {"matched_slot": "belt"})
    recent.hub.record_comparison(foreign, {"matched_slot": "belt"}, update=True, meta={"pob_text": BELT})
    recent.hub.record_comparison(foreign, {"matched_slot": "belt"})  # copied again: still known
    asked: list[str] = []
    xml = tmp_path / "build.xml"
    xml.write_text("<PathOfBuilding2/>", encoding="utf-8")
    recent.session["loaded_build"]["pob_xml_path"] = str(xml)
    monkeypatch.setattr(main_mod.pob_engine, "available", lambda: True)
    monkeypatch.setattr(main_mod.pob_engine, "compare_item", lambda _xml, text: asked.append(text))
    monkeypatch.setattr(main_mod, "translate_item_offline", lambda _text: pytest.fail("translated again"))
    assert len(recent.names()) == 1
    assert asked == [BELT]


def test_a_deleted_session_is_said(recent, monkeypatch):
    recent.compare(BELT)
    assert recent.client.get("/api/overlay/recent-items", params={"session_id": "gone"}).status_code == 404
