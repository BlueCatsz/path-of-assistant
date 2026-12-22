"""The PoE 2 tools a local model can call.

A local model has no shell, so it cannot use ``scripts/poe2_tool.py`` like the other providers do.
Each tool here is one function: ``_tool`` stores the description the model reads next to it, and
``dispatch_local_tool`` runs it in-process.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from app.passive_respec import GOALS, MAX_POINTS, MODES, passive_respec, remember_for_chat
from app.passive_tree import get_passive_tree
from app.pob_details import build_section, stored_build_xml
from app.pob_engine import pob_engine
from app.pob_gems import search_gems
from app.pob_parser import find_local_pob2_builds, parse_pob_xml
from app.tools import trade_price
from app.tools.pob_try import GEM_FORMAT, MINION_FORMAT, what_if
from app.tools.trade import build_trade_search_link
from app.tools.wiki import get_poe2_wiki_page, query_poe2_items, query_poe2_skills, search_poe2_wiki
from app.upgrade_links import MAX_UPGRADES, upgrades_with_links

logger = logging.getLogger(__name__)

MAX_TOOL_RESULT_CHARS = 8000
_PRICE_TOOL = "poe2_trade_price"

Args = dict[str, Any]
Handler = Callable[[Args], Awaitable[Any]]
_definitions: dict[str, dict[str, Any]] = {}
_handlers: dict[str, Handler] = {}

_TEXT: dict[str, Any] = {"type": "string"}
_NUMBER: dict[str, Any] = {"type": "number"}
_TEXT_LIST: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
_BUILD_ID = {**_TEXT, "description": "PoB2 build id from build context."}
_CLASS = {**_TEXT, "description": "The build's class, for class-specific passives"}
_ASCENDANCY = {**_TEXT, "description": "The build's ascendancy"}


def _whole(maximum: int) -> dict[str, Any]:
    return {"type": "integer", "minimum": 1, "maximum": maximum}


def _tool(name: str, description: str, properties: dict[str, Any], required: tuple[str, ...] = ()) -> Callable[[Handler], Handler]:
    """Register the function below as the tool ``name`` (OpenAI's function format)."""

    def register(handler: Handler) -> Handler:
        parameters: dict[str, Any] = {"type": "object", "properties": properties}
        if required:
            parameters["required"] = list(required)
        _definitions[name] = {
            "type": "function",
            "function": {"name": name, "description": description, "parameters": parameters},
        }
        _handlers[name] = handler
        return handler

    return register


def _limit(args: Args, default: int, maximum: int, key: str = "limit") -> int:
    return max(1, min(int(args.get(key) or default), maximum))


def _texts(args: Args, key: str) -> list[str]:
    return [str(value) for value in args.get(key) or [] if str(value).strip()]


@_tool(
    "poe2_tree_search",
    "Search the 5,422-node PoE 2 passive tree by name/stat.",
    {
        "query": _TEXT,
        "node_type": {**_TEXT, "enum": ["all", "keystone", "notable", "ascendancy"]},
        "class_origin": _TEXT,
        "ascendancy": _ASCENDANCY,
        "limit": _whole(20),
    },
)
async def _tree_search(args: Args) -> Any:
    return get_passive_tree().search_nodes(
        query=args.get("query"),
        node_type=args.get("node_type") or "all",
        class_origin=args.get("class_origin"),
        ascendancy=args.get("ascendancy") or None,
        limit=_limit(args, 10, 20),
    )


@_tool(
    "poe2_tree_path",
    "Exact BFS shortest passive route from allocated node IDs or a class start.",
    {"targets": _TEXT_LIST, "allocated": _TEXT_LIST, "start": _TEXT, "class_name": _CLASS, "ascendancy": _ASCENDANCY},
    required=("targets",),
)
async def _tree_path(args: Args) -> Any:
    tree = get_passive_tree()
    targets, allocated = _texts(args, "targets"), _texts(args, "allocated")
    if allocated:
        return tree.plan_from_allocated(
            allocated, targets, class_name=args.get("class_name") or None, ascendancy=args.get("ascendancy") or None
        )
    if args.get("start"):
        return tree.plan_path(start=str(args["start"]), targets=targets)
    return {"error": "Provide allocated node IDs or start class."}


@_tool(
    "poe2_tree_nearby",
    "Find unallocated keystones/notables within N passive points.",
    {
        "allocated": _TEXT_LIST,
        "max_distance": _whole(20),
        "stat_filter": _TEXT,
        "limit": _whole(20),
        "class_name": _CLASS,
        "ascendancy": _ASCENDANCY,
    },
    required=("allocated",),
)
async def _tree_nearby(args: Args) -> Any:
    return get_passive_tree().find_nearby_unallocated(
        _texts(args, "allocated"),
        max_distance=_limit(args, 8, 20, "max_distance"),
        stat_filter=args.get("stat_filter"),
        limit=_limit(args, 12, 20),
        class_name=args.get("class_name") or None,
        ascendancy=args.get("ascendancy") or None,
    )


@_tool("poe2_wiki_search", "Search poe2wiki.net MediaWiki API.", {"query": _TEXT, "limit": _whole(8)}, required=("query",))
async def _wiki_search(args: Args) -> Any:
    return await search_poe2_wiki(str(args.get("query") or ""), limit=_limit(args, 5, 8))


@_tool("poe2_wiki_page", "Read a poe2wiki.net page by exact title.", {"title": _TEXT}, required=("title",))
async def _wiki_page(args: Args) -> Any:
    return await get_poe2_wiki_page(str(args.get("title") or ""))


@_tool(
    "poe2_query_items",
    "Query poe2wiki.net Cargo item DB.",
    {"name": _TEXT, "item_class": _TEXT, "rarity": _TEXT, "stat": _TEXT, "limit": _whole(12)},
)
async def _query_items(args: Args) -> Any:
    return await query_poe2_items(
        name=args.get("name"),
        item_class=args.get("item_class"),
        rarity=args.get("rarity"),
        stat_contains=args.get("stat"),
        limit=_limit(args, 8, 12),
    )


@_tool(
    "poe2_query_skills",
    "Query poe2wiki.net Cargo active skills DB.",
    {"name": _TEXT, "weapon": _TEXT, "stat": _TEXT, "limit": _whole(12)},
)
async def _query_skills(args: Args) -> Any:
    return await query_poe2_skills(
        name=args.get("name"),
        item_class_restriction=args.get("weapon"),
        stat_contains=args.get("stat"),
        limit=_limit(args, 8, 12),
    )


@_tool(
    "poe2_search_gems",
    "Query PoB2 gems and supports that fit a skill.",
    {
        "name": _TEXT,
        "for_skill": _TEXT,
        "query": _TEXT,
        "kind": {**_TEXT, "enum": ["all", "skill", "support"]},
        "limit": _whole(40),
    },
)
async def _search_gems(args: Args) -> Any:
    return await asyncio.to_thread(
        search_gems, args.get("name"), args.get("for_skill"), args.get("query"), args.get("kind") or "all", _limit(args, 20, 40)
    )


@_tool(
    "poe2_pob_build_section",
    "Fetch a raw section (Items, Skills, Tree, Config, Build, Notes) from a stored PoB2 build id.",
    {"build_id": _TEXT, "section": _TEXT},
    required=("build_id",),
)
async def _pob_build_section(args: Args) -> Any:
    return build_section(str(args.get("build_id") or ""), args.get("section"))


@_tool("poe2_list_local_pob_builds", "List saved local Path of Building 2 XML builds on this PC (newest first).", {})
async def _list_local_builds(_args: Args) -> Any:
    builds = find_local_pob2_builds()
    return {"count": len(builds), "builds": builds[:20]}


@_tool(
    "poe2_read_local_pob_build",
    "Read a compact summary (level, stats, resistances, skills, gear names) of the latest or named local PoB2 XML build.",
    {"name": {**_TEXT, "description": "Optional build name (omit for the most recently saved build)."}},
)
async def _read_local_build(args: Args) -> Any:
    builds = find_local_pob2_builds()
    if not builds:
        return {"error": "No saved local PoB2 builds found."}
    wanted = str(args.get("name") or "").strip().lower()
    chosen = next((b for b in builds if wanted in b["name"].lower()), None)
    if not chosen:
        return {"error": f"No local build matching '{wanted}'.", "available": [b["name"] for b in builds[:15]]}
    xml_text = Path(chosen["path"]).read_text(encoding="utf-8", errors="replace")
    parsed = parse_pob_xml(xml_text, source_url=f"pob2-local://{chosen['name']}")
    variant = (parsed.get("variants") or [{}])[0]
    return {
        "name": chosen["name"],
        "level": parsed.get("level"),
        "title": parsed.get("title"),
        "pob_stats": parsed.get("pob_stats"),
        "items": [
            {"slot": it.get("slot_label") or it.get("slot"), "name": it.get("name"), "rarity": it.get("rarity")}
            for it in (variant.get("items") or [])[:18]
        ],
        "skills": [
            {"name": s.get("name"), "supports": [sp.get("name") for sp in s.get("supports") or []]}
            for s in (variant.get("skills") or [])[:12]
        ],
        "keystones": [k.get("name") for k in (variant.get("passives") or {}).get("keystones") or []],
    }


@_tool(
    "poe2_passive_respec",
    "Which passives to take next, or to refund and spend again, measured in PoB2 (about 20 seconds).",
    {
        "build_id": _BUILD_ID,
        "mode": {**_TEXT, "enum": list(MODES), "description": "next: spend new points."},
        "goal": {**_TEXT, "enum": list(GOALS)},
        "points": _whole(MAX_POINTS),
    },
    required=("build_id",),
)
async def _passive_respec(args: Args) -> Any:
    build_id = str(args.get("build_id") or "").strip().lower()
    build_xml, error = stored_build_xml(build_id)
    if error:
        return error
    result = await asyncio.to_thread(
        passive_respec,
        build_xml,
        pob_engine,
        goal=args.get("goal") if args.get("goal") in GOALS else "no_loss",
        mode=args.get("mode") if args.get("mode") in MODES else "respec",
        points=_limit(args, 5, MAX_POINTS, "points"),
    )
    if result["ok"]:
        result["build_id"] = build_id
        remember_for_chat(build_id, result)
    return result


_TRY_LISTS = {
    "config": "PoB2 Config options, e.g. conditionEnemyFrozen=false.",
    "gems": GEM_FORMAT,
    "add_passives": "Names or ids; the way to each is taken too. 'set 2: <name>': weapon set 2 only.",
    "remove_passives": "Names or ids.",
    "minions": MINION_FORMAT,
    "items": "English item texts, worn together.",
    "slots": "The slot of each item, in the same order.",
    "mods": "Extra mod lines on the character.",
}


@_tool(
    "poe2_pob_try",
    "PoB2's before/after of the build with every given change together on a temporary copy. "
    "main_skill applies to both sides, and so does config unless only config changes.",
    {
        "build_id": _BUILD_ID,
        "main_skill": {**_TEXT, "description": "Skill of the build to measure."},
        "skill_part": {**_TEXT, "description": "Part of that skill, e.g. its explosion."},
        **{key: {**_TEXT_LIST, "description": text} for key, text in _TRY_LISTS.items()},
    },
    required=("build_id",),
)
async def _pob_try(args: Args) -> Any:
    options: dict[str, Any] = {key: [str(v) for v in args[key]] for key in _TRY_LISTS if isinstance(args.get(key), list)}
    options |= {key: str(args[key]) for key in ("main_skill", "skill_part") if args.get(key)}
    return await asyncio.to_thread(what_if, str(args.get("build_id") or ""), **options)


@_tool(
    "poe2_pob_upgrades",
    "Run headless PoB2 what-if calculations to find the best item upgrades and build "
    "budget-capped pathofexile.com/trade2 links using official stat IDs.",
    {
        "build_id": _BUILD_ID,
        "slot": {**_TEXT, "description": "Optional paperdoll slot (e.g. leftRing, helmet)."},
        "max_price": {**_NUMBER, "description": "Optional budget cap."},
        "price_currency": {**_TEXT, "description": "exalted (default), divine, chaos."},
        "limit": {"type": "integer", "description": "Max slots to return (default 3)."},
    },
    required=("build_id",),
)
async def _pob_upgrades(args: Args) -> Any:
    build_xml, error = stored_build_xml(str(args.get("build_id") or ""))
    if error:
        return error
    return await upgrades_with_links(
        build_xml,
        slot=args.get("slot") or None,
        limit=_limit(args, 3, MAX_UPGRADES),
        max_price=args.get("max_price"),
        currency=args.get("price_currency"),
    )


# Tool argument -> its name in a trade search (``tools/trade.py``)
_TRADE_KEYS = {
    "category": "category",
    "rarity": "rarity",
    "name": "item_name",
    "stats": "stats",
    "min_pdps": "min_pdps",
    "max_level": "max_level",
    "max_price": "max_price",
    "price_currency": "price_currency",
    "league": "league",
}
_TRADE_PROPERTIES = {
    **dict.fromkeys(_TRADE_KEYS, _TEXT),
    "stats": _TEXT_LIST,
    "min_pdps": _NUMBER,
    "max_level": {"type": "integer"},
    "max_price": _NUMBER,
}


def _trade_spec(args: Args) -> dict[str, Any]:
    return {key: args[name] for name, key in _TRADE_KEYS.items() if args.get(name) not in (None, "", [])}


@_tool("poe2_trade_search_link", "Build a pathofexile.com/trade2 search URL with official stat IDs.", _TRADE_PROPERTIES)
async def _trade_search_link(args: Args) -> Any:
    return await build_trade_search_link(_trade_spec(args))


@_tool(_PRICE_TOOL, "Opt-in rate-limited live trade2 price check (off by default).", _TRADE_PROPERTIES)
async def _trade_price(args: Args) -> Any:
    if not trade_price.price_check_enabled():
        return {
            "error": "price_check_disabled",
            "message": "Live trade price check is turned off by default. Use poe2_trade_search_link instead.",
        }
    return await trade_price.price_check(_trade_spec(args))


def get_local_llm_tools(*, include_price_check: bool | None = None) -> list[dict[str, Any]]:
    """The tools to offer; the price check only while the player has it switched on."""
    if include_price_check is None:
        include_price_check = trade_price.price_check_enabled()
    return [tool for name, tool in _definitions.items() if include_price_check or name != _PRICE_TOOL]


async def dispatch_local_tool(name: str, arguments: Any) -> Any:
    """Run one tool. A failure is an answer the model can read, never the end of the chat turn."""
    handler = _handlers.get(name)
    if not handler:
        return {"error": f"Unknown tool: {name}"}
    try:
        return await handler(arguments if isinstance(arguments, dict) else {})
    except Exception as exc:  # noqa: BLE001 - keep local loop resilient
        logger.warning("Local LLM tool %s failed: %s", name, exc, exc_info=True)
        return {"error": "tool_failed", "message": str(exc)}


def compact_json(payload: Any) -> str:
    """A tool result for the model: no indentation, no empty top-level fields, and valid JSON when it is shortened."""
    if isinstance(payload, dict):
        payload = {key: value for key, value in payload.items() if value not in (None, "", [], {})}
    full = text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    room = MAX_TOOL_RESULT_CHARS
    while len(text) > MAX_TOOL_RESULT_CHARS:
        # Each quote in the cut text takes two characters, so one cut is not always enough
        room -= 200
        text = json.dumps({"shortened": full[:room]}, ensure_ascii=False)
    return text
