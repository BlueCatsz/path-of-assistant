from __future__ import annotations

import json
from typing import Any

from app.config import get_settings
from app.item_parser import parse_poe2_items
from app.passive_tree import get_passive_tree
from app.tools.page_reader import read_poe2_page
from app.tools.tavily_search import search_poe2_web
from app.tools.wiki import (
    get_poe2_wiki_page,
    query_poe2_items,
    query_poe2_passives,
    query_poe2_skills,
    search_poe2_wiki,
)

ALLOWED_SEARCH_DOMAINS = [
    "poe2db.tw",
    "mobalytics.gg",
    "www.poe2wiki.net",
]


def get_claude_tools(sources_mode: str = "full") -> list[dict[str, Any]]:
    """Return PoE 2 retrieval & calculator tools with prompt caching.

    - sources_mode='full': poe2wiki.net + Tavily/web_search + Firecrawl/Jina + item parser
    - sources_mode='wiki_only': ONLY poe2wiki.net MediaWiki API + item parser (zero Tavily/Firecrawl)
    """
    settings = get_settings()
    tools: list[dict[str, Any]] = []

    if sources_mode == "full":
        if settings.tavily_api_key:
            tools.append(
                {
                    "name": "search_poe2_web",
                    "description": (
                        "Search mobalytics.gg/poe-2/builds, poe2db.tw, and poe2wiki.net via Tavily "
                        "to find current Path of Exile 2 build guides, unique items, gems, and mods. "
                        "Set `site` to 'mobalytics' for build guides, 'poe2db' for datamined item/gem "
                        "numbers, or 'all' for broad searches. Follow up with read_poe2_page on the "
                        "best URL to inspect full details."
                    ),
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Search query (e.g. 'Deadeye Lightning Arrow build', 'Dualstring Bow unique').",
                            },
                            "site": {
                                "type": "string",
                                "enum": ["all", "mobalytics", "poe2db", "wiki"],
                                "description": "Target site filter.",
                                "default": "all",
                            },
                            "max_results": {
                                "type": "integer",
                                "description": "Maximum results (1-8).",
                                "default": 5,
                            },
                        },
                        "required": ["query"],
                    },
                }
            )
        else:
            tools.append(
                {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": 5,
                    "allowed_domains": ALLOWED_SEARCH_DOMAINS,
                }
            )

    tools.extend(
        [
            {
                "name": "search_poe2_wiki",
                "description": (
                    "Search the official Path of Exile 2 community wiki (poe2wiki.net) via the "
                    "MediaWiki API. Use this FIRST for game mechanics, skills, ascendancies, "
                    "ailments, spirit, passive keystones, and general PoE 2 rules."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Search query (e.g. 'Lightning Arrow', 'Deadeye', 'Spirit', 'Freeze').",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Maximum number of results to return (1-8).",
                            "default": 5,
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "get_poe2_wiki_page",
                "description": (
                    "Fetch the clean full text and stat tables of a specific poe2wiki.net article "
                    "by exact title returned from search_poe2_wiki."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": "Exact wiki page title (e.g. 'Deadeye', 'Lightning Arrow', 'Culling Strike').",
                        },
                    },
                    "required": ["title"],
                },
            },
            {
                "name": "query_poe2_items",
                "description": (
                    "Query the structured poe2wiki.net Cargo item database (free, instant JSON) "
                    "to look up exact Unique items, base weapon/armour types, implicit/explicit mods, "
                    "and drop levels. Great for 'Widowhail', 'Unique Bows', or items granting 'Spirit'."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Partial or exact item name (e.g. 'Widowhail')."},
                        "item_class": {"type": "string", "description": "Item class (e.g. 'Bow', 'Quiver', 'Amulet', 'Boots')."},
                        "rarity": {"type": "string", "description": "Rarity filter (e.g. 'Unique', 'Normal')."},
                        "stat_contains": {"type": "string", "description": "Text to match inside item modifiers (e.g. 'Spirit', 'Arrow')."},
                        "limit": {"type": "integer", "default": 8},
                    },
                },
            },
            {
                "name": "query_poe2_skills",
                "description": (
                    "Query the structured poe2wiki.net Cargo skill database for exact PoE 2 active "
                    "skill descriptions, stats, cast times, and weapon restrictions."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Partial or exact skill name (e.g. 'Lightning Arrow')."},
                        "item_class_restriction": {"type": "string", "description": "Weapon restriction (e.g. 'Bow')."},
                        "stat_contains": {"type": "string", "description": "Keyword in skill stats/description."},
                        "limit": {"type": "integer", "default": 8},
                    },
                },
            },
            {
                "name": "search_passive_tree",
                "description": (
                    "Search the full local Path of Exile 2 passive skill tree (5,400+ nodes: all "
                    "Keystones, Notables, Ascendancy nodes, and Small passives) by name or stat "
                    "keywords. Returns exact in-game stats AND exact passive point distance from "
                    "the player's starting class (e.g. Ranger, Monk, Witch, Warrior, Mercenary, "
                    "Sorceress, Huntress, Druid). Use this FIRST for passive tree & ascendancy questions."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Multi-keyword search across node names and stats (e.g. 'lightning bow', 'evasion energy shield', 'Acrobatics').",
                        },
                        "node_type": {
                            "type": "string",
                            "enum": ["all", "keystone", "notable", "ascendancy", "small"],
                            "default": "all",
                        },
                        "class_origin": {
                            "type": "string",
                            "description": "Player's class or ascendancy (e.g. 'Ranger', 'Deadeye', 'Monk') to compute exact point distance from start.",
                        },
                        "ascendancy": {
                            "type": "string",
                            "description": "Filter specifically to an ascendancy class (e.g. 'Deadeye', 'Gemling Legionnaire', 'Invoker').",
                        },
                        "limit": {"type": "integer", "default": 12},
                    },
                },
            },
            {
                "name": "plan_passive_path",
                "description": (
                    "Deterministically compute the shortest connected passive skill tree path "
                    "(BFS graph pathing) from a starting class or node to 1-6 target Keystones/Notables. "
                    "Returns exact total passive points required, all Keystones/Notables/Jewel Sockets "
                    "along the route, and the exact summed stats across every allocated node."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "start": {
                            "type": "string",
                            "description": "Starting class/ascendancy (e.g. 'Ranger', 'Deadeye', 'Monk') or node name.",
                        },
                        "targets": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of 1-6 target Keystone or Notable names (e.g. ['Acrobatics', 'Falcon Dive']).",
                        },
                    },
                    "required": ["start", "targets"],
                },
            },
            {
                "name": "find_nearby_notables",
                "description": (
                    "Find the closest reachable Keystones and Notables within a given passive point "
                    "radius of an anchor node or class start, optionally filtered by stat keywords "
                    "(e.g. 'crit', 'evasion', 'bow', 'lightning')."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "anchor": {
                            "type": "string",
                            "description": "Class name or node name to search around (e.g. 'Ranger', 'Acrobatics').",
                        },
                        "max_distance": {
                            "type": "integer",
                            "description": "Max passive points away (1-20).",
                            "default": 8,
                        },
                        "stat_filter": {
                            "type": "string",
                            "description": "Optional stat keywords to filter nearby nodes (e.g. 'lightning', 'evasion').",
                        },
                        "limit": {"type": "integer", "default": 12},
                    },
                    "required": ["anchor"],
                },
            },
        ]
    )

    if sources_mode == "full":
        tools.append(
            {
                "name": "read_poe2_page",
                "description": (
                    "Read a full JS-rendered or data-heavy page from poe2db.tw, mobalytics.gg, or "
                    "poe2wiki.net as clean Markdown via Firecrawl. Use this after search_poe2_web "
                    "finds a relevant Mobalytics build guide URL or poe2db.tw page so you can "
                    "inspect exact gear, skill links, and numerical stats."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "url": {
                            "type": "string",
                            "description": "Full https:// URL from poe2db.tw, mobalytics.gg, or poe2wiki.net.",
                        },
                        "focus_hint": {
                            "type": "string",
                            "description": "Optional note on what section you are inspecting (e.g. 'Gear & Bow mods').",
                        },
                    },
                    "required": ["url"],
                },
            }
        )

    tools.append(
        {
            "name": "parse_poe2_item",
            "description": (
                "Deterministically parse one or more Path of Exile 2 Ctrl+C clipboard item blocks "
                "and compute exact Physical DPS (pDPS), Elemental DPS (eDPS, plus fire/cold/lightning DPS), "
                "Total DPS, crit chance, resistances, and life/ES/spirit totals. Always use this instead of doing weapon DPS math mentally."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "raw_text": {
                        "type": "string",
                        "description": "Raw Ctrl+C item text copied from Path of Exile 2.",
                    },
                },
                "required": ["raw_text"],
            },
            "cache_control": {"type": "ephemeral"},
        }
    )

    return tools


def describe_tool_status(tool_name: str, tool_input: dict[str, Any]) -> str:
    if tool_name == "search_poe2_web":
        site = tool_input.get("site", "all")
        q = tool_input.get("query", "")
        target = {
            "mobalytics": "mobalytics.gg",
            "poe2db": "poe2db.tw",
            "wiki": "poe2wiki.net",
        }.get(site, "poe2db.tw & mobalytics.gg")
        return f"Searching {target} for '{q}'..." if q else f"Searching {target}..."
    if tool_name == "web_search":
        q = tool_input.get("query", "")
        return f"Searching poe2db.tw & mobalytics.gg for '{q}'..." if q else "Searching poe2db.tw & mobalytics.gg..."
    if tool_name == "search_poe2_wiki":
        return f"Searching poe2wiki.net for '{tool_input.get('query', '')}'..."
    if tool_name == "get_poe2_wiki_page":
        return f"Reading wiki article: {tool_input.get('title', '')}..."
    if tool_name == "query_poe2_items":
        q = tool_input.get("name") or tool_input.get("item_class") or tool_input.get("stat_contains") or "items"
        return f"Querying poe2wiki Cargo items ({q})..."
    if tool_name == "query_poe2_skills":
        q = tool_input.get("name") or tool_input.get("stat_contains") or "skills"
        return f"Querying poe2wiki Cargo skills ({q})..."
    if tool_name == "query_poe2_passives":
        q = tool_input.get("ascendancy_class") or tool_input.get("name") or tool_input.get("stat_contains") or "passives"
        return f"Querying poe2wiki Cargo passives ({q})..."
    if tool_name == "search_passive_tree":
        q = tool_input.get("query") or tool_input.get("ascendancy") or tool_input.get("node_type") or "nodes"
        return f"Searching PoE 2 passive tree ({q})..."
    if tool_name == "plan_passive_path":
        targets = ", ".join(tool_input.get("targets") or [])
        return f"Calculating exact passive path to {targets or 'targets'}..."
    if tool_name == "find_nearby_notables":
        return f"Scanning nearby Keystones & Notables around {tool_input.get('anchor', 'anchor')}..."
    if tool_name == "read_poe2_page":
        url = tool_input.get("url", "")
        if "mobalytics.gg" in url:
            return "Reading Mobalytics build guide (Firecrawl)..."
        if "poe2db.tw" in url:
            return "Reading poe2db.tw stats & modifiers (Firecrawl)..."
        return "Reading PoE 2 source page..."
    if tool_name == "parse_poe2_item":
        return "Calculating exact item DPS & stats..."
    return f"Running {tool_name}..."


async def execute_custom_tool(tool_name: str, tool_input: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    """Execute a client-side tool and return (json_string_result, cited_sources)."""
    sources: list[dict[str, str]] = []

    if tool_name == "search_poe2_web":
        result = await search_poe2_web(
            query=str(tool_input.get("query", "")),
            site=str(tool_input.get("site", "all")),
            max_results=int(tool_input.get("max_results", 5)),
        )
        for item in result.get("results", []):
            if item.get("url"):
                sources.append(
                    {
                        "title": item.get("title") or item.get("domain") or "PoE 2 Source",
                        "url": item["url"],
                        "domain": item.get("domain", ""),
                    }
                )
    elif tool_name == "search_poe2_wiki":
        result = await search_poe2_wiki(
            query=str(tool_input.get("query", "")),
            limit=int(tool_input.get("limit", 5)),
        )
    elif tool_name == "get_poe2_wiki_page":
        result = await get_poe2_wiki_page(title=str(tool_input.get("title", "")))
        if "url" in result and "error" not in result:
            sources.append(
                {
                    "title": result.get("title") or "poe2wiki.net",
                    "url": result["url"],
                    "domain": "poe2wiki.net",
                }
            )
    elif tool_name == "query_poe2_items":
        result = await query_poe2_items(
            name=tool_input.get("name"),
            item_class=tool_input.get("item_class"),
            rarity=tool_input.get("rarity"),
            stat_contains=tool_input.get("stat_contains"),
            limit=int(tool_input.get("limit", 8)),
        )
        for it in result.get("items", [])[:3]:
            if it.get("url"):
                sources.append({"title": it["name"], "url": it["url"], "domain": "poe2wiki.net"})
    elif tool_name == "query_poe2_skills":
        result = await query_poe2_skills(
            name=tool_input.get("name"),
            item_class_restriction=tool_input.get("item_class_restriction"),
            stat_contains=tool_input.get("stat_contains"),
            limit=int(tool_input.get("limit", 8)),
        )
        for sk in result.get("skills", [])[:3]:
            if sk.get("url"):
                sources.append({"title": sk["name"], "url": sk["url"], "domain": "poe2wiki.net"})
    elif tool_name == "query_poe2_passives":
        result = await query_poe2_passives(
            name=tool_input.get("name"),
            ascendancy_class=tool_input.get("ascendancy_class"),
            stat_contains=tool_input.get("stat_contains"),
            keystones_only=bool(tool_input.get("keystones_only", False)),
            notables_only=bool(tool_input.get("notables_only", False)),
            limit=int(tool_input.get("limit", 10)),
        )
        for pv in result.get("passives", [])[:3]:
            if pv.get("url"):
                sources.append({"title": pv["name"], "url": pv["url"], "domain": "poe2wiki.net"})
    elif tool_name == "read_poe2_page":
        result = await read_poe2_page(
            url=str(tool_input.get("url", "")),
            focus_hint=tool_input.get("focus_hint"),
        )
        if "url" in result and "error" not in result:
            url = result["url"]
            domain = (
                "mobalytics.gg"
                if "mobalytics.gg" in url
                else ("poe2db.tw" if "poe2db.tw" in url else "poe2wiki.net")
            )
            label = (
                result.get("title")
                or tool_input.get("focus_hint")
                or url.split("/")[-1].replace("-", " ").title()
                or domain
            )
            sources.append({"title": label, "url": url, "domain": domain})
    elif tool_name == "search_passive_tree":
        tree = get_passive_tree()
        result = tree.search_nodes(
            query=tool_input.get("query"),
            node_type=str(tool_input.get("node_type", "all")),
            class_origin=tool_input.get("class_origin"),
            ascendancy=tool_input.get("ascendancy"),
            limit=int(tool_input.get("limit", 12)),
        )
        sources.append(
            {
                "title": f"PoE 2 Passive Skill Tree (v{tree.version})",
                "url": "https://www.poe2wiki.net/wiki/Passive_skill",
                "domain": "poe2wiki.net",
            }
        )
    elif tool_name == "plan_passive_path":
        tree = get_passive_tree()
        result = tree.plan_path(
            start=str(tool_input.get("start", "")),
            targets=[str(t) for t in (tool_input.get("targets") or [])],
        )
        sources.append(
            {
                "title": f"PoE 2 Passive Tree Pathing (v{tree.version})",
                "url": "https://www.poe2wiki.net/wiki/Passive_skill",
                "domain": "poe2wiki.net",
            }
        )
    elif tool_name == "find_nearby_notables":
        tree = get_passive_tree()
        result = tree.find_nearby_notables(
            anchor=str(tool_input.get("anchor", "")),
            max_distance=int(tool_input.get("max_distance", 8)),
            stat_filter=tool_input.get("stat_filter"),
            limit=int(tool_input.get("limit", 12)),
        )
        sources.append(
            {
                "title": f"PoE 2 Passive Tree Clusters (v{tree.version})",
                "url": "https://www.poe2wiki.net/wiki/Passive_skill",
                "domain": "poe2wiki.net",
            }
        )
    elif tool_name == "parse_poe2_item":
        items = parse_poe2_items(str(tool_input.get("raw_text", "")))
        result = {"items": items, "count": len(items)}
    else:
        result = {"error": f"Unknown tool: {tool_name}"}

    return json.dumps(result, ensure_ascii=False), sources
