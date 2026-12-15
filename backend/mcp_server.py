"""Path of Assistant (PoE 2 Oracle) — Model Context Protocol (MCP) Server.

Exposes the deterministic Path of Exile 2 backend tools over MCP stdio so any
MCP-compatible client (Antigravity, Claude Desktop, Claude Code, Cursor, Codex,
Gemini CLI, OpenCode, etc.) can call them directly without running FastAPI or
the Next.js frontend.

Note: MCP mode exposes all deterministic data, calculation, and build-import
tools, but does NOT include the browser-based interactive UI (Passive Tree
Canvas, Equipment Paperdoll, Skills Grid, Mobalytics visual panel, drag-to-chat,
or Build Environments UI). See `mcp-setup.md` for details.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, Literal

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ModuleNotFoundError:
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from app.item_parser import parse_poe2_items
from app.mobalytics_parser import fetch_and_parse_mobalytics_build
from app.passive_tree import get_passive_tree
from app.pob_parser import (
    find_local_pob2_builds,
    import_local_pob2_xml,
    import_pob2_build,
)
from app.tools.wiki import (
    get_poe2_wiki_page,
    query_poe2_items,
    query_poe2_skills,
    search_poe2_wiki,
)

# Log strictly to stderr so stdout stays clean for MCP JSON-RPC frames.
logging.basicConfig(stream=sys.stderr, level=logging.WARNING)

mcp = _MCPServer(
    "poe2-oracle",
    instructions=(
        "Deterministic Path of Exile 2 (PoE 2) tools: offline v1.0 Passive Skill Tree "
        "search & BFS pathing (5,422 nodes), poe2wiki.net MediaWiki/Cargo item & skill "
        "queries, Ctrl+C item DPS & resistance parsing, Path of Building 2 (PoB2) "
        "share-code/pobb.in/local XML import, and Mobalytics build parsing."
    ),
)


@mcp.tool()
def poe2_tree_search(
    query: str | None = None,
    node_type: Literal["all", "keystone", "notable", "ascendancy", "small"] = "all",
    class_origin: str | None = None,
    ascendancy: str | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    """Search the offline PoE 2 v1.0 Passive Skill Tree (5,422 nodes) by name, stat text, type, class origin, or ascendancy."""
    return get_passive_tree().search_nodes(
        query=query,
        node_type=node_type,
        class_origin=class_origin,
        ascendancy=ascendancy,
        limit=limit,
    )


@mcp.tool()
def poe2_tree_path(start: str, targets: list[str]) -> dict[str, Any]:
    """Compute the exact BFS shortest passive tree path, passive point cost, and summed route stats from a starting class or node to one or more target nodes."""
    return get_passive_tree().plan_path(start=start, targets=targets)


@mcp.tool()
def poe2_tree_nearby(
    anchor: str,
    max_distance: int = 8,
    stat_filter: str | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    """Find notable/keystone passive nodes within `max_distance` hops of an anchor node or class start, optionally filtered by stat text."""
    return get_passive_tree().find_nearby_notables(
        anchor=anchor,
        max_distance=max_distance,
        stat_filter=stat_filter,
        limit=limit,
    )


@mcp.tool()
async def poe2_wiki_search(query: str, limit: int = 5) -> dict[str, Any]:
    """Search official poe2wiki.net MediaWiki pages for PoE 2 mechanics, items, skills, or bosses."""
    return await search_poe2_wiki(query, limit=limit)


@mcp.tool()
async def poe2_wiki_page(title: str) -> dict[str, Any]:
    """Fetch the full text and metadata of an exact poe2wiki.net page title."""
    return await get_poe2_wiki_page(title)


@mcp.tool()
async def poe2_query_items(
    name: str | None = None,
    item_class: str | None = None,
    rarity: str | None = None,
    stat_contains: str | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Query the poe2wiki.net Cargo item database by name, item class, rarity, or stat substring."""
    return await query_poe2_items(
        name=name,
        item_class=item_class,
        rarity=rarity,
        stat_contains=stat_contains,
        limit=limit,
    )


@mcp.tool()
async def poe2_query_skills(
    name: str | None = None,
    weapon_restriction: str | None = None,
    stat_contains: str | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Query the poe2wiki.net Cargo skill gem database by name, weapon restriction, or stat substring."""
    return await query_poe2_skills(
        name=name,
        item_class_restriction=weapon_restriction,
        stat_contains=stat_contains,
        limit=limit,
    )


@mcp.tool()
def poe2_parse_items(raw_text: str) -> dict[str, Any]:
    """Deterministically parse one or more PoE 2 Ctrl+C item text blocks (exact pDPS, eDPS, Total DPS, crit, defences, and resistances)."""
    items = parse_poe2_items(raw_text)
    return {"count": len(items), "items": items}


@mcp.tool()
async def poe2_import_pob(code_or_url: str) -> dict[str, Any]:
    """Import a Path of Building 2 (PoB2) share code, pobb.in URL, or pastebin.com URL. Returns authoritative <PlayerStat> values (DPS, Life/ES/Spirit, EHP, Act-adjusted resistances), <Config>, items, skills, and passives."""
    return await import_pob2_build(code_or_url)


@mcp.tool()
def poe2_list_local_pob_builds() -> dict[str, Any]:
    """List saved local Path of Building 2 (.xml) build files found in the user's Documents/Path of Building (PoE2)/Builds folders."""
    builds = find_local_pob2_builds()
    return {"count": len(builds), "builds": builds}


@mcp.tool()
async def poe2_import_local_pob(file_path: str | None = None) -> dict[str, Any]:
    """Read and parse the most recently modified (or specified `file_path`) local Path of Building 2 XML build file."""
    return await import_local_pob2_xml(file_path=file_path)


@mcp.tool()
async def poe2_parse_mobalytics(url: str) -> dict[str, Any]:
    """Fetch and parse a https://mobalytics.gg/poe-2/builds/... build guide (requires FIRECRAWL_API_KEY in backend/.env)."""
    return await fetch_and_parse_mobalytics_build(url)


def main() -> None:
    os.chdir(BACKEND_DIR)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
