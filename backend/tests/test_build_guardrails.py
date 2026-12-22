"""Tests for deterministic build-health and build-guide drift guardrails."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

import app.build_guide as guide_mod
import app.main as main_mod
from app import agent
from app.build_guardrails import evaluate_build_guardrails, format_guardrails_for_prompt
from app.build_guide import parse_guide
from app.sessions import SessionStore


def _sample_guide() -> dict:
    payload = {
        "name": "Endgame LA Deadeye",
        "inventory_slots": [
            {
                "inventory_id": "Amulet1",
                "unique_name": "Astramentis",
                "level_interval": [1, 100],
            },
            {
                "inventory_id": "Ring1",
                "unique_name": "Kalandra's Touch",
                "level_interval": [1, 100],
            },
            {
                "inventory_id": "Belt1",
                "level_interval": [1, 100],
                "additional_text": "Heavy Belt\n1. Maximum Life\n2. Fire Resistance",
            },
            {
                "inventory_id": "Boots1",
                "level_interval": [90, 100],
                "unique_name": "Late Game Boots",
            },
        ],
        "skills": [
            {
                "id": "Metadata/Items/Gems/SkillGemLightningArrow",
                "support_skills": [
                    {"id": "Metadata/Items/Gems/SupportGemMartialTempoTwo"},
                    {"id": "Metadata/Items/Gems/SupportGemChain"},
                ],
            },
            {
                "id": "Metadata/Items/Gems/SkillGemTornadoShot",
                "level_interval": [1, 100],
            },
        ],
    }
    return parse_guide("endgame.build", json.dumps(payload).encode("utf-8"))


def test_resistances_and_resources_warnings_are_deterministic():
    build = {
        "level": 80,
        "pob_stats": {
            "resistances": {
                "fire": 62,
                "fire_overcap": 0,
                "cold": 75,
                "cold_overcap": 6,
                "lightning": 75,
                "lightning_overcap": 28,
                "chaos": -20,
            },
            "defence": {"spirit_unreserved": -10, "mana_unreserved": 120},
        },
    }
    report = evaluate_build_guardrails(build)
    assert report["has_checks"] is True
    messages = [w["message"] for w in report["warnings"]]
    assert any("Fire Resistance uncapped: 62% (needs +13% to reach 75%)" in m for m in messages)
    assert any("Cold Resistance low overcap: 75% (+6% overcap" in m for m in messages)
    assert not any("Lightning Resistance" in m for m in messages)
    assert any("Chaos Resistance negative: -20%" in m for m in messages)
    assert any("Negative unreserved Spirit: -10" in m for m in messages)
    assert report["warnings"][0]["severity"] == "critical"


def test_guide_uniques_skills_tiers_and_slot_gaps(monkeypatch, tmp_path):
    (tmp_path / "Data").mkdir()
    (tmp_path / "Data" / "Gems.lua").write_text(
        'return {\n'
        '\t["a"] = { name = "Rapid Attacks II", gameId = "Metadata/Items/Gems/SupportGemMartialTempoTwo" },\n'
        '\t["b"] = { name = "Chain", gameId = "Metadata/Items/Gems/SupportGemChain" },\n'
        '}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(guide_mod, "find_pob2_install", lambda: tmp_path)
    guide = _sample_guide()
    build = {
        "level": 80,
        "pob_stats": {
            "resistances": {
                "fire": 75,
                "fire_overcap": 25,
                "cold": 75,
                "cold_overcap": 25,
                "lightning": 75,
                "lightning_overcap": 25,
                "chaos": 20,
            }
        },
        "variants": [
            {
                "items": [
                    {"slot": "amulet", "name": "Astramentis", "modifiers": ["+100 to all Attributes"]},
                    {"slot": "belt", "name": "Old Belt", "modifiers": ["+50 to maximum Life"]},
                ],
                "skills": [
                    {
                        "name": "Lightning Arrow",
                        "supports": [{"name": "Rapid Attacks I"}],
                    }
                ],
            }
        ],
    }
    report = evaluate_build_guardrails(build, guide)
    assert report["guide"]["required_uniques"]["equipped"] == [{"slot": "amulet", "name": "Astramentis"}]
    # Late Game Boots starts at level 90, so it must NOT warn at level 80
    assert report["guide"]["required_uniques"]["missing"] == [{"slot": "leftRing", "name": "Kalandra's Touch"}]
    assert report["guide"]["skills"]["missing"] == ["Tornado Shot"]
    assert report["guide"]["skills"]["missing_supports"] == [{"skill": "Lightning Arrow", "support": "Chain"}]
    assert report["guide"]["skills"]["tier_mismatches"] == [{"skill": "Lightning Arrow", "support": "Rapid Attacks II"}]
    assert report["guide"]["slot_gaps"] == [{"slot": "belt", "missing": ["Fire Resistance"]}]

    text = format_guardrails_for_prompt(report)
    assert "### Build Guardrails & Guide Drift" in text
    assert "Kalandra's Touch" in text
    assert "Core guide uniques equipped" in text
    assert "Astramentis (amulet)" in text


def test_noop_without_build_or_guide_and_aligned_summary():
    empty = evaluate_build_guardrails(None, None)
    assert empty["has_checks"] is False
    assert format_guardrails_for_prompt(empty) == ""

    aligned = evaluate_build_guardrails(
        {
            "pob_stats": {
                "resistances": {
                    "fire": 75, "fire_overcap": 20,
                    "cold": 75, "cold_overcap": 20,
                    "lightning": 75, "lightning_overcap": 20,
                    "chaos": 10,
                }
            }
        }
    )
    rendered = format_guardrails_for_prompt(aligned)
    assert "All checked resistances, resources, and guide targets are aligned." in rendered


def test_agent_injects_guardrails_and_updates_context_hash():
    guide = _sample_guide()
    build = {
        "title": "Test Deadeye",
        "level": 80,
        "pob_stats": {"resistances": {"fire": 50, "cold": 75, "cold_overcap": 30, "lightning": 75, "lightning_overcap": 30, "chaos": 10}},
        "variants": [{"items": [{"slot": "amulet", "name": "Astramentis"}], "skills": []}],
    }
    prompt_no_guide = agent._format_compact_build(build)
    prompt_with_guide = agent._format_compact_build(build, build_guide=guide)
    assert "Fire Resistance uncapped: 50% (needs +25%" in prompt_no_guide
    assert "Kalandra's Touch" in prompt_with_guide

    h1 = agent._compute_context_hash(None, build, "wiki_only")
    h2 = agent._compute_context_hash(None, build, "wiki_only", build_guide=guide)
    assert h1 != h2

    # Tiny max_chars budget must still keep guardrails protected (never trimmed)
    tight = agent._format_compact_build(build, max_chars=200, build_guide=guide)
    assert "### Build Guardrails & Guide Drift" in tight


def test_setup_window_counts_the_guardrails_of_the_open_session(monkeypatch, tmp_path):
    store = SessionStore(tmp_path / "guardrails.db")
    monkeypatch.setattr(main_mod, "session_store", store)
    client = TestClient(main_mod.app)

    build = {
        "level": 80,
        "pob_stats": {"resistances": {"fire": 60, "cold": 75, "cold_overcap": 20, "lightning": 75, "lightning_overcap": 20, "chaos": 0}},
        "variants": [{"items": [], "skills": []}],
    }
    sid = store.create_session(env_key="pob2://test", loaded_build=build)["id"]
    session = store.get_session(sid, include_messages=False)
    store.set_guide(session, _sample_guide())

    data = evaluate_build_guardrails(build, store.get_guide(session))
    assert data["has_checks"] is True
    assert any(w["category"] == "resistances" and "60%" in w["message"] for w in data["warnings"])
    assert any(w["category"] == "uniques" for w in data["warnings"])
    status = client.get("/api/setup/status", params={"session_id": sid}).json()
    assert status["session"]["guardrails_count"] == len(data["warnings"])


def test_chaos_inoculation_suppresses_negative_chaos_res_warning():
    stats = {"resistances": {"fire": 75, "fire_overcap": 20, "chaos": -60}}
    ci_flat = {"pob_stats": stats, "passives": {"keystones": [{"id": "1", "name": "Chaos Inoculation"}]}}
    ci_variant = {"pob_stats": stats, "variants": [{"passives": {"keystones": [{"name": "Chaos Inoculation"}]}}]}
    for build in (ci_flat, ci_variant):
        report = evaluate_build_guardrails(build)
        assert not any("Chaos Resistance" in w["message"] for w in report["warnings"])
        assert report["resistances"]["chaos"]["immune"] is True

    plain = evaluate_build_guardrails({"pob_stats": stats, "passives": {"keystones": [{"name": "Iron Reflexes"}]}})
    assert any("Chaos Resistance negative: -60%" in w["message"] for w in plain["warnings"])


def test_doryanis_prototype_makes_negative_lightning_res_a_note_not_a_warning():
    stats = {"resistances": {"fire": 75, "fire_overcap": 20, "cold": 40, "lightning": -181}}
    prototype = {
        "name": "Doryani's Prototype",
        "modifiers": [
            "Lightning Resistance does not affect Lightning damage taken",
            "Enemies in your Presence have Lightning Resistance equal to yours",
        ],
    }
    for build in (
        {"pob_stats": stats, "items": [prototype]},
        {"pob_stats": stats, "variants": [{"items": [prototype]}]},
    ):
        report = evaluate_build_guardrails(build)
        lightning = [w for w in report["warnings"] if "Lightning" in w["message"]]
        assert [w["severity"] for w in lightning] == ["info"]
        assert "Doryani's Prototype" in lightning[0]["message"]
        assert report["resistances"]["lightning"]["ignored"] is True
        # The other elements are still checked
        assert any(w["severity"] == "critical" and "Cold Resistance uncapped" in w["message"] for w in report["warnings"])

    # In the second weapon set / stash the item does nothing
    unequipped = evaluate_build_guardrails({"pob_stats": stats, "items": [], "swap_items": [prototype]})
    assert any(w["severity"] == "critical" and "-181%" in w["message"] for w in unequipped["warnings"])


def test_guide_check_reads_the_open_variant_as_the_web_app_sends_it(monkeypatch, tmp_path):
    """The chat gets gear and skills at the top level; the session keeps them under ``variants``."""
    data = tmp_path / "Data"
    data.mkdir()
    (data / "Gems.lua").write_text(
        """return {
\t["Metadata/Items/Gems/SkillGemLightningArrow"] = {
\t\tname = "Lightning Arrow",
\t},
\t["Metadata/Items/Gems/SkillGemTornadoShot"] = {
\t\tname = "Tornado Shot",
\t},
}""",
        encoding="utf-8",
    )
    monkeypatch.setattr(guide_mod, "find_pob2_install", lambda: tmp_path)
    guide = _sample_guide()
    variant = {
        "title": "Main",
        "items": [
            {"slot": "amulet", "name": "Astramentis", "modifiers": ["+100 to all Attributes"]},
            {"slot": "belt", "name": "Old Belt", "modifiers": ["+50 to maximum Life"]},
        ],
        "skills": [{"name": "Lightning Arrow", "supports": []}],
    }
    character = {"title": "Test Deadeye", "level": 80, "pob_stats": {"resistances": {"fire": 50}}}
    stored = {**character, "variants": [variant]}
    # The fields ChatInterface.tsx puts in ``loadedBuildContext``
    sent = {
        **character,
        "active_variant_title": variant["title"],
        "items": variant["items"],
        "swap_items": [],
        "skills": variant["skills"],
        "passives": {},
    }

    report = evaluate_build_guardrails(sent, guide)
    assert report == evaluate_build_guardrails(stored, guide)
    assert report["guide"]["skills"]["missing"] == ["Tornado Shot"]
    assert report["guide"]["slot_gaps"] == [{"slot": "belt", "missing": ["Fire Resistance"]}]

    def guardrails(build: dict) -> str:
        return agent._format_compact_build(build, build_guide=guide).split("### Build Guardrails")[1]

    assert guardrails(sent) == guardrails(stored)
    assert "Missing guide active skill: Tornado Shot" in guardrails(sent)
    assert "Missing guide active skill: Lightning Arrow" not in guardrails(sent)
    assert "Missing guide unique on amulet" not in guardrails(sent)


def test_prompt_checks_the_guide_against_the_open_variant():
    guide = _sample_guide()
    build = {
        "title": "Two variants",
        "level": 80,
        "active_variant_title": "Endgame",
        "variants": [
            {"title": "Leveling", "items": [{"slot": "amulet", "name": "Old Amulet"}], "skills": []},
            {"title": "Endgame", "items": [{"slot": "amulet", "name": "Astramentis"}], "skills": []},
        ],
    }
    prompt = agent._format_compact_build(build, build_guide=guide)
    assert "Astramentis (amulet)" in prompt
    assert "Missing guide unique on amulet" not in prompt
