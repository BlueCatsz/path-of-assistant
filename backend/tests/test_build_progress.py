"""Progress over time: which numbers are kept, and what is marked as no real progress."""

from __future__ import annotations

import pytest

from app import sessions
from app.build_progress import points, progress_key, snapshot
from app.sessions import SessionStore


def build(dps=1000.4, life=2000, level="90", skill="Ice Shot", source="CombinedDPS", **config):
    return {
        "url": "pob2-local://Bow", "pob_character": "abc", "level": level, "main_skill": skill,
        "pob_stats": {"offence": {"dps": dps, "dps_source": source}, "defence": {"life": life, "ehp": 9000.6},
                      "resistances": {"fire": 75, "cold": 60, "lightning": -10, "chaos": 0}},
        "pob_config": {"inputs": config},
        "variants": [{"items": [{"name": "Storm Song"}]}],
    }


def history(*builds):
    return points([(n, snapshot(b)) for n, b in enumerate(builds)])


def test_only_numbers_and_settings_are_kept():
    kept = snapshot(build())
    assert {k: v for k, v in kept.items() if k != "setup"} == {
        "level": 90, "dps": 1000, "life": 2000, "energy_shield": 0, "ehp": 9001, "fire": 75, "cold": 60, "lightning": -10, "chaos": 0}
    assert "Storm Song" not in str(kept)


def test_a_build_without_numbers_and_a_skill_without_damage():
    assert snapshot({"url": "pob2-local://Bow"}) is None
    assert snapshot(build(dps=0))["dps"] is None
    assert snapshot(build(level=""))["level"] is None


@pytest.mark.parametrize(("change", "skill_changed", "config_changed"), [
    ({"life": 2100}, False, []),
    ({"skill": "Tornado Shot"}, True, []),
    ({"source": "FullDPS"}, True, []),
    ({"conditionEnemyChilled": True, "multiplierRage": 30}, False, ["Enemy Chilled", "Rage"]),
    ({"conditionEnemyChilled": False}, False, []),  # switched off is the same as never set
])
def test_what_else_changed_is_said(change, skill_changed, config_changed):
    first, second = history(build(), build(**change))
    assert (first["skill_changed"], first["config_changed"]) == (False, [])
    assert (second["skill_changed"], second["config_changed"]) == (skill_changed, config_changed)


def test_a_config_that_was_switched_off_again_is_marked_both_times():
    assert [p["config_changed"] for p in history(build(), build(usePowerCharges=True), build())] == \
        [[], ["Use Power Charges"], ["Use Power Charges"]]


def test_each_character_in_each_file_has_its_own_history():
    assert progress_key(build()) != progress_key({**build(), "pob_character": "other"})
    assert progress_key(build()) != progress_key({**build(), "url": "pob2-local://Plan"})
    assert progress_key({"url": "https://mobalytics.gg/x"}) == ""


def test_the_same_numbers_are_not_saved_twice_and_old_points_drop_out(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "MAX_PROGRESS_POINTS", 3)
    store = SessionStore(tmp_path / "s.db")
    assert store.add_progress("a", snapshot(build(life=1))) is True
    assert store.add_progress("a", snapshot(build(life=1))) is False
    assert store.add_progress("b", snapshot(build(life=1))) is True
    for life in (2, 3, 1):
        store.add_progress("a", snapshot(build(life=life)))
    assert [numbers["life"] for _at, numbers in store.list_progress("a")] == [2, 3, 1]
    store.clear_progress("a")
    assert store.list_progress("a") == [] and len(store.list_progress("b")) == 1
