from __future__ import annotations

import json
from pathlib import Path

from app.economy_cache import EconomyCache, log_price_mismatch
from app.mobalytics_parser import parse_mobalytics_html


def test_economy_cache_disk_lookup_and_currency_conversion(tmp_path: Path):
    cache_file = tmp_path / "economy_cache.json"
    cache_file.write_text(
        json.dumps(
            {
                "league": "Conquerors of Wraeclast",
                "source": "fixture",
                "updated_at": 9_999_999_999,
                "chaos_per_div": 120.0,
                "exalted_per_div": 600.0,
                "entries": [
                    {
                        "name": "Headhunter",
                        "variant": "Heavy Belt",
                        "category": "UniqueAccessory",
                        "div_value": 45.5,
                        "details_id": "headhunter",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    ec = EconomyCache(cache_path=cache_file)
    assert ec.is_stale is False
    entry = ec.lookup("headhunter", "heavy belt")
    assert entry is not None
    assert entry.div_value == 45.5
    assert entry.chaos_value == 45.5 * 120.0
    assert ec.to_divine(240, "chaos") == 2.0
    assert ec.to_divine(300, "exalted") == 0.5
    assert ec.to_divine(5, "divine") == 5.0


def test_log_price_mismatch_respects_threshold(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("POA_DEBUG_TURNS", "1")
    log_file = tmp_path / "debug_turns.jsonl"
    # 1.2x divergence should not log
    assert log_price_mismatch(item_name="TestUnique", local_div=5.0, live_div=6.0, log_path=log_file) is False
    assert not log_file.exists()
    # 3.0x divergence should log
    assert log_price_mismatch(item_name="TestUnique", local_div=5.0, live_div=15.0, context="find_best:Belt", log_path=log_file) is True
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["event"] == "LOCAL_VS_LIVE_MISMATCH"
    assert payload["divergence_ratio"] == 3.0
    assert payload["context"] == "find_best:Belt"


def test_parse_mobalytics_html_offline_extracts_guide_notes():
    state = {
        "poe2State": {
            "apollo": {
                "graphqlV2": {
                    "queries": [
                        {
                            "state": {
                                "data": [
                                    {
                                        "game": {
                                            "documents": {
                                                "userGeneratedDocumentBySlug": {
                                                    "data": {
                                                        "slugifiedName": "shatter-tactician",
                                                        "author": {"name": "Pohx"},
                                                        "tags": {"data": [{"name": "League Starter"}]},
                                                        "data": {
                                                            "name": "Shatter Tactician",
                                                            "buildVariants": {
                                                                "values": [
                                                                    {
                                                                        "id": "v1",
                                                                        "equipment": {
                                                                            "amulet": {
                                                                                "commonItem": {
                                                                                    "name": "Gold Amulet",
                                                                                    "isUnique": False,
                                                                                    "modifiers": ["+45 to Spirit"],
                                                                                }
                                                                            }
                                                                        },
                                                                        "skillGems": {"gems": []},
                                                                        "passiveTree": {"mainTree": {"selectedSlugs": []}},
                                                                    }
                                                                ]
                                                            },
                                                        },
                                                        "content": [
                                                            {
                                                                "__typename": "NgfDocumentCmWidgetRichTextSimplifiedV2",
                                                                "data": {
                                                                    "title": "Gear Priority",
                                                                    "simplifiedContent": "<p>Keep Spirit capped first.</p>",
                                                                },
                                                            }
                                                        ],
                                                    }
                                                }
                                            }
                                        }
                                    }
                                ]
                            }
                        }
                    ]
                }
            }
        }
    }
    html = f"<html><head></head><body><script>window.__PRELOADED_STATE__ = {json.dumps(state)};</script></body></html>"
    parsed = parse_mobalytics_html(html, "local-html://shatter.html")
    assert parsed["title"] == "Shatter Tactician"
    assert parsed["author"] == "Pohx"
    assert "Keep Spirit capped first." in parsed["guide_notes"]
    assert parsed["variants"][0]["items"][0]["modifiers"] == ["+45 to Spirit"]


def test_prices_of_a_league_counted_in_exalted_become_divines():
    from app.economy_cache import _per_divine

    # Standard on poe.ninja, 2026-12-22: everything is priced in exalted
    unit, chaos, exalted = _per_divine({"primary": "exalted", "rates": {"divine": 0.07083, "chaos": 0.8167}})
    assert round(14.12 * unit, 2) == 1.0
    assert (round(chaos, 2), round(exalted, 2)) == (11.53, 14.12)
    assert _per_divine({"primary": "divine", "rates": {"exalted": 302.3, "chaos": 27.56}}) == (1.0, 27.56, 302.3)
    assert _per_divine({"rates": {"exalted": 302.3, "chaos": 27.56}}) == (1.0, 27.56, 302.3)
    assert _per_divine({"primary": "exalted", "rates": {}}) is None
