from __future__ import annotations

import json
from pathlib import Path

from app.mobalytics_parser import parse_mobalytics_html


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
