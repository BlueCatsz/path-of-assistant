"""Zero-dependency OpenAI-compatible local LLM provider (Ollama, llama.cpp / llama-server, etc.).

Talks directly to ``{OLLAMA_BASE_URL}/chat/completions`` via ``httpx`` (already a core backend
dependency), streams assistant tokens, and dispatches native tool calls in-process against the
existing deterministic PoE 2 tools (passive tree, wiki/Cargo, gems, raw PoB2 sections, trade links,
and opt-in rate-limited price checks).

Prompt ordering keeps the static system prompt strictly in message[0] so local engines (Ollama,
llama.cpp) and OpenAI-compatible servers can reuse KV-cache prefixes across turns.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator
from typing import Any

import httpx

from app.passive_tree import get_passive_tree
from app.pob_details import build_section
from app.pob_gems import search_gems
from app.passive_respec import GOALS, MAX_POINTS, MODES, passive_respec, remember_for_chat
from app.tools import trade_price
from app.tools.pob_try import GEM_FORMAT, MINION_FORMAT, what_if
from app.tools.trade import build_trade_search_link
from app.tools.wiki import (
    get_poe2_wiki_page,
    query_poe2_items,
    query_poe2_skills,
    search_poe2_wiki,
)

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 6
MAX_TOOL_RESULT_CHARS = 8000
_REACHABILITY_CACHE_TTL_S = 10.0
_TEXT_LIST: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
_reachability_cache: dict[str, tuple[float, bool]] = {}


def normalize_base_url(base_url: str) -> str:
    """Normalize an Ollama or OpenAI-compatible server URL to end with ``/v1``."""
    raw = (base_url or "http://127.0.0.1:11434/v1").strip().rstrip("/")
    if not raw:
        raw = "http://127.0.0.1:11434/v1"
    # Users often paste a full endpoint from docs; reduce it back to the server base.
    for suffix in ("/chat/completions", "/completions", "/models", "/api/chat", "/api/generate", "/api/tags"):
        if raw.lower().endswith(suffix):
            raw = raw[: -len(suffix)].rstrip("/")
            break
    if raw.endswith("/v1"):
        return raw
    if raw.endswith("/api"):
        return raw[:-4] + "/v1"
    return raw + "/v1"


def is_ollama_url(base_url: str) -> bool:
    """Heuristic check for native Ollama servers (port 11434 or ``/api`` path)."""
    raw = (base_url or "").strip().lower().rstrip("/")
    return ":11434" in raw or raw.endswith("/api")


def _root_url(base_url: str) -> str:
    v1 = normalize_base_url(base_url)
    return v1[:-3] if v1.endswith("/v1") else v1


def _auth_headers(api_key: str = "") -> dict[str, str]:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def _parse_models_payload(data: Any) -> list[dict[str, str]]:
    """Parse OpenAI ``/v1/models`` or Ollama ``/api/tags`` responses into ``[{id, label}]``."""
    seen: dict[str, str] = {}
    if isinstance(data, dict):
        items = data.get("data") or data.get("models") or []
        if isinstance(items, list):
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                model_id = str(entry.get("id") or entry.get("name") or "").strip()
                if model_id and model_id not in seen:
                    label = str(entry.get("label") or entry.get("name") or model_id).strip()
                    seen[model_id] = label
    return [{"id": k, "label": v} for k, v in seen.items()]


def list_local_llm_models(
    base_url: str,
    api_key: str = "",
    timeout: float = 5.0,
) -> list[dict[str, str]]:
    """Query ``/v1/models`` with fallback to Ollama's ``/api/tags``."""
    v1 = normalize_base_url(base_url)
    root = _root_url(base_url)
    headers = _auth_headers(api_key)
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            for url in (f"{v1}/models", f"{root}/api/tags"):
                try:
                    resp = client.get(url)
                    if resp.status_code == 200:
                        models = _parse_models_payload(resp.json())
                        if models:
                            return models
                except (httpx.HTTPError, ValueError):
                    continue
    except Exception as exc:  # noqa: BLE001 - local server may be stopped
        logger.debug("Local LLM model listing failed for %s: %s", base_url, exc)
    return []


def is_local_llm_reachable(base_url: str, timeout: float = 1.5, use_cache: bool = True) -> bool:
    """Fast check whether the local OpenAI-compatible server is responding."""
    v1 = normalize_base_url(base_url)
    now = time.monotonic()
    if use_cache:
        cached = _reachability_cache.get(v1)
        if cached and now - cached[0] < _REACHABILITY_CACHE_TTL_S:
            return cached[1]
    root = _root_url(base_url)
    ok = False
    try:
        with httpx.Client(timeout=timeout) as client:
            for url in (f"{v1}/models", f"{root}/api/tags"):
                try:
                    resp = client.get(url)
                    if resp.status_code < 500:
                        ok = True
                        break
                except httpx.HTTPError:
                    continue
    except Exception:  # noqa: BLE001
        ok = False
    if use_cache:
        _reachability_cache[v1] = (now, ok)
    return ok


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def get_local_llm_status(
    base_url: str,
    api_key: str = "",
    timeout: float = 2.0,
) -> dict[str, Any]:
    """Query Ollama's native ``/api/ps`` to report which local models are currently loaded in VRAM."""
    root = _root_url(base_url)
    headers = _auth_headers(api_key)
    empty: dict[str, Any] = {
        "reachable": False,
        "loaded_count": 0,
        "vram_bytes": 0,
        "vram_gb": 0.0,
        "loaded_models": [],
    }
    try:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            resp = client.get(f"{root}/api/ps")
            if resp.status_code != 200:
                return empty
            data = resp.json()
    except (httpx.HTTPError, ValueError, OSError):
        return empty
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return {**empty, "reachable": True}
    loaded: list[dict[str, Any]] = []
    total_vram = 0
    for item in models:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if not name:
            continue
        vram_bytes = _safe_int(item.get("size_vram"))
        size_bytes = _safe_int(item.get("size"))
        total_vram += vram_bytes
        loaded.append(
            {
                "name": name,
                "size_bytes": size_bytes,
                "size_vram_bytes": vram_bytes,
                "vram_gb": round(vram_bytes / (1024**3), 2),
                "expires_at": str(item.get("expires_at") or ""),
            }
        )
    return {
        "reachable": True,
        "loaded_count": len(loaded),
        "vram_bytes": total_vram,
        "vram_gb": round(total_vram / (1024**3), 2),
        "loaded_models": loaded,
    }


def unload_local_llm_models(
    base_url: str,
    model: str | None = None,
    api_key: str = "",
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Ask Ollama to unload ``model`` (or every currently loaded model) from GPU VRAM immediately."""
    root = _root_url(base_url)
    headers = _auth_headers(api_key)
    targets = [model.strip()] if model and model.strip() else [
        m["name"] for m in get_local_llm_status(base_url, api_key=api_key, timeout=2.0)["loaded_models"]
    ]
    unloaded: list[str] = []
    errors: list[str] = []
    if targets:
        try:
            with httpx.Client(timeout=timeout, headers=headers) as client:
                for name in targets:
                    try:
                        resp = client.post(
                            f"{root}/api/generate",
                            json={"model": name, "keep_alive": 0},
                        )
                        if resp.status_code == 200:
                            unloaded.append(name)
                        else:
                            errors.append(f"{name}: HTTP {resp.status_code}")
                    except httpx.HTTPError as exc:
                        errors.append(f"{name}: {exc}")
        except OSError as exc:
            errors.append(str(exc))
    status = get_local_llm_status(base_url, api_key=api_key, timeout=2.0)
    return {"unloaded": unloaded, "errors": errors, "status": status}


def _compact_json(payload: Any) -> str:
    """Serialize tool output without indentation noise, dropping empty fields at top level."""
    if isinstance(payload, dict):
        cleaned = {k: v for k, v in payload.items() if v not in (None, "", [], {})}
    else:
        cleaned = payload
    text = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[: MAX_TOOL_RESULT_CHARS - 24] + '...[truncated]"}'
    return text


def get_local_llm_tools(*, include_price_check: bool | None = None) -> list[dict[str, Any]]:
    """Return compact OpenAI-format tool definitions wrapping existing deterministic PoE 2 tools."""
    if include_price_check is None:
        include_price_check = trade_price.price_check_enabled()

    tools: list[dict[str, Any]] = [
        {
            "type": "function",
            "function": {
                "name": "poe2_tree_search",
                "description": "Search the 5,422-node PoE 2 passive tree by name/stat.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "node_type": {"type": "string", "enum": ["all", "keystone", "notable", "ascendancy"]},
                        "class_origin": {"type": "string"},
                        "ascendancy": {"type": "string", "description": "The build's ascendancy"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_tree_path",
                "description": "Exact BFS shortest passive route from allocated node IDs or a class start.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "targets": {"type": "array", "items": {"type": "string"}},
                        "allocated": {"type": "array", "items": {"type": "string"}},
                        "start": {"type": "string"},
                        "class_name": {"type": "string", "description": "The build's class, for class-specific passives"},
                        "ascendancy": {"type": "string", "description": "The build's ascendancy"},
                    },
                    "required": ["targets"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_tree_nearby",
                "description": "Find unallocated keystones/notables within N passive points.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "allocated": {"type": "array", "items": {"type": "string"}},
                        "max_distance": {"type": "integer", "minimum": 1, "maximum": 20},
                        "stat_filter": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                        "class_name": {"type": "string", "description": "The build's class, for class-specific passives"},
                        "ascendancy": {"type": "string", "description": "The build's ascendancy"},
                    },
                    "required": ["allocated"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_wiki_search",
                "description": "Search poe2wiki.net MediaWiki API.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 8},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_wiki_page",
                "description": "Read a poe2wiki.net page by exact title.",
                "parameters": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}},
                    "required": ["title"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_query_items",
                "description": "Query poe2wiki.net Cargo item DB.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "item_class": {"type": "string"},
                        "rarity": {"type": "string"},
                        "stat": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 12},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_query_skills",
                "description": "Query poe2wiki.net Cargo active skills DB.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "weapon": {"type": "string"},
                        "stat": {"type": "string"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 12},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_search_gems",
                "description": "Query PoB2 gems and supports that fit a skill.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "for_skill": {"type": "string"},
                        "query": {"type": "string"},
                        "kind": {"type": "string", "enum": ["all", "skill", "support"]},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 40},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_pob_build_section",
                "description": "Fetch a raw section (Items, Skills, Tree, Config, Build, Notes) from a stored PoB2 build id.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "build_id": {"type": "string"},
                        "section": {"type": "string"},
                    },
                    "required": ["build_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_list_local_pob_builds",
                "description": "List saved local Path of Building 2 XML builds on this PC (newest first).",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_read_local_pob_build",
                "description": "Read a compact summary (level, stats, resistances, skills, gear names) of the latest or named local PoB2 XML build.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Optional build name (omit for the most recently saved build)."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_passive_respec",
                "description": "Which passives to take next, or to refund and spend again, measured in PoB2 (about 20 seconds).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "build_id": {"type": "string", "description": "PoB2 build id from build context."},
                        "mode": {"type": "string", "enum": list(MODES), "description": "next: spend new points."},
                        "goal": {"type": "string", "enum": list(GOALS)},
                        "points": {"type": "integer", "minimum": 1, "maximum": MAX_POINTS},
                    },
                    "required": ["build_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_pob_try",
                "description": (
                    "PoB2's before/after of the build with every given change together on a temporary copy. "
                    "main_skill applies to both sides, and so does config unless only config changes."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "build_id": {"type": "string", "description": "PoB2 build id from build context."},
                        "main_skill": {"type": "string", "description": "Skill of the build to measure."},
                        "skill_part": {"type": "string", "description": "Part of that skill, e.g. its explosion."},
                        "config": {**_TEXT_LIST, "description": "PoB2 Config options, e.g. conditionEnemyFrozen=false."},
                        "gems": {**_TEXT_LIST, "description": GEM_FORMAT},
                        "add_passives": {**_TEXT_LIST, "description": "Names or ids; the way to each is taken too. 'set 2: <name>': weapon set 2 only."},
                        "remove_passives": {**_TEXT_LIST, "description": "Names or ids."},
                        "minions": {**_TEXT_LIST, "description": MINION_FORMAT},
                        "items": {**_TEXT_LIST, "description": "English item texts, worn together."},
                        "slots": {**_TEXT_LIST, "description": "The slot of each item, in the same order."},
                        "mods": {**_TEXT_LIST, "description": "Extra mod lines on the character."},
                    },
                    "required": ["build_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_pob_upgrades",
                "description": (
                    "Run headless PoB2 what-if calculations to find the best item upgrades and build "
                    "budget-capped pathofexile.com/trade2 links using official stat IDs."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "build_id": {"type": "string", "description": "PoB2 build id from build context."},
                        "slot": {"type": "string", "description": "Optional paperdoll slot (e.g. leftRing, helmet)."},
                        "max_price": {"type": "number", "description": "Optional budget cap."},
                        "price_currency": {"type": "string", "description": "exalted (default), divine, chaos."},
                        "limit": {"type": "integer", "description": "Max slots to return (default 3)."},
                    },
                    "required": ["build_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "poe2_trade_search_link",
                "description": "Build a pathofexile.com/trade2 search URL with official stat IDs.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string"},
                        "rarity": {"type": "string"},
                        "name": {"type": "string"},
                        "stats": {"type": "array", "items": {"type": "string"}},
                        "min_pdps": {"type": "number"},
                        "max_level": {"type": "integer"},
                        "max_price": {"type": "number"},
                        "price_currency": {"type": "string"},
                        "league": {"type": "string"},
                    },
                },
            },
        },
    ]

    if include_price_check:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "poe2_trade_price",
                    "description": "Opt-in rate-limited live trade2 price check (off by default).",
                    "parameters": tools[-1]["function"]["parameters"],
                },
            }
        )

    return tools


async def dispatch_local_tool(name: str, arguments: dict[str, Any]) -> Any:
    """Execute one deterministic PoE 2 tool call in-process."""
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if name == "poe2_tree_search":
            tree = get_passive_tree()
            return tree.search_nodes(
                query=args.get("query"),
                node_type=args.get("node_type") or "all",
                class_origin=args.get("class_origin"),
                ascendancy=args.get("ascendancy") or None,
                limit=max(1, min(int(args.get("limit") or 10), 20)),
            )
        if name == "poe2_tree_path":
            tree = get_passive_tree()
            targets = [str(t) for t in (args.get("targets") or []) if str(t).strip()]
            allocated = [str(a) for a in (args.get("allocated") or []) if str(a).strip()]
            if allocated:
                return tree.plan_from_allocated(
                    allocated,
                    targets,
                    class_name=args.get("class_name") or None,
                    ascendancy=args.get("ascendancy") or None,
                )
            if args.get("start"):
                return tree.plan_path(start=str(args["start"]), targets=targets)
            return {"error": "Provide allocated node IDs or start class."}
        if name == "poe2_tree_nearby":
            tree = get_passive_tree()
            allocated = [str(a) for a in (args.get("allocated") or []) if str(a).strip()]
            return tree.find_nearby_unallocated(
                allocated,
                max_distance=max(1, min(int(args.get("max_distance") or 8), 20)),
                stat_filter=args.get("stat_filter"),
                limit=max(1, min(int(args.get("limit") or 12), 20)),
                class_name=args.get("class_name") or None,
                ascendancy=args.get("ascendancy") or None,
            )
        if name == "poe2_wiki_search":
            return await search_poe2_wiki(
                str(args.get("query") or ""),
                limit=max(1, min(int(args.get("limit") or 5), 8)),
            )
        if name == "poe2_wiki_page":
            return await get_poe2_wiki_page(str(args.get("title") or ""))
        if name == "poe2_query_items":
            return await query_poe2_items(
                name=args.get("name"),
                item_class=args.get("item_class"),
                rarity=args.get("rarity"),
                stat_contains=args.get("stat"),
                limit=max(1, min(int(args.get("limit") or 8), 12)),
            )
        if name == "poe2_query_skills":
            return await query_poe2_skills(
                name=args.get("name"),
                item_class_restriction=args.get("weapon"),
                stat_contains=args.get("stat"),
                limit=max(1, min(int(args.get("limit") or 8), 12)),
            )
        if name == "poe2_search_gems":
            return await asyncio.to_thread(
                search_gems,
                args.get("name"),
                args.get("for_skill"),
                args.get("query"),
                args.get("kind") or "all",
                max(1, min(int(args.get("limit") or 20), 40)),
            )
        if name == "poe2_pob_build_section":
            return build_section(str(args.get("build_id") or ""), args.get("section"))
        if name == "poe2_list_local_pob_builds":
            from app.pob_parser import find_local_pob2_builds

            builds = find_local_pob2_builds()
            return {"count": len(builds), "builds": builds[:20]}
        if name == "poe2_read_local_pob_build":
            from pathlib import Path as _Path

            from app.pob_parser import find_local_pob2_builds, parse_pob_xml

            builds = find_local_pob2_builds()
            if not builds:
                return {"error": "No saved local PoB2 builds found."}
            wanted = str(args.get("name") or "").strip().lower()
            chosen = builds[0]
            if wanted:
                match = next((b for b in builds if wanted in b["name"].lower()), None)
                if not match:
                    return {"error": f"No local build matching '{wanted}'.", "available": [b["name"] for b in builds[:15]]}
                chosen = match
            xml_text = _Path(chosen["path"]).read_text(encoding="utf-8", errors="replace")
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
                    {"name": s.get("name"), "supports": [sp.get("name") for sp in (s.get("supports") or [])]}
                    for s in (variant.get("skills") or [])[:12]
                ],
                "keystones": [k.get("name") for k in ((variant.get("passives") or {}).get("keystones") or [])],
            }
        if name == "poe2_passive_respec":
            from app.pob_details import stored_build_xml
            from app.pob_engine import pob_engine

            bid = str(args.get("build_id") or "").strip().lower()
            build_xml, error = stored_build_xml(bid)
            if error:
                return error
            result = await asyncio.to_thread(
                passive_respec,
                build_xml,
                pob_engine,
                goal=args.get("goal") if args.get("goal") in GOALS else "no_loss",
                mode=args.get("mode") if args.get("mode") in MODES else "respec",
                points=max(1, min(int(args.get("points") or 5), MAX_POINTS)),
            )
            if result["ok"]:
                result["build_id"] = bid
                remember_for_chat(bid, result)
            return result
        if name == "poe2_pob_try":
            texts = ("config", "gems", "add_passives", "remove_passives", "minions", "items", "slots", "mods")
            options = {key: [str(v) for v in args[key]] for key in texts if isinstance(args.get(key), list)}
            options |= {key: str(args[key]) for key in ("main_skill", "skill_part") if args.get(key)}
            return await asyncio.to_thread(what_if, str(args.get("build_id") or ""), **options)
        if name == "poe2_pob_upgrades":
            import functools
            import re as _re

            from app import pob_parser
            from app.item_upgrades import find_upgrades
            from app.pob_engine import pob_engine

            bid = str(args.get("build_id") or "").strip().lower()
            if not _re.fullmatch(r"[0-9a-f]{40}", bid):
                return {"error": "Pass the 40-char 'PoB2 build id' from the build context."}
            xml_path = pob_parser.BUILD_XML_CACHE_DIR / f"{bid}.xml"
            if not xml_path.is_file():
                return {"error": "That PoB2 build snapshot is not stored here."}
            build_xml = xml_path.read_text(encoding="utf-8", errors="replace")
            # PoB2 calls are blocking LuaJIT round-trips: keep them off the event loop.
            audit = await asyncio.to_thread(pob_engine.audit_items, build_xml)
            if not audit:
                return {"error": "PoB2 could not audit the items of this build."}
            found = await asyncio.to_thread(
                find_upgrades,
                audit,
                functools.partial(pob_engine.try_mods, build_xml),
                args.get("slot") or None,
            )
            limit = max(1, min(int(args.get("limit") or 3), 10))
            max_price = args.get("max_price")
            currency = args.get("price_currency")
            out = []
            for up in found[:limit]:
                spec = dict(up.pop("trade_spec"))
                if max_price is not None:
                    spec["max_price"] = max_price
                    spec["price_currency"] = currency or "exalted"
                link = await build_trade_search_link(spec)
                up["trade_url"] = None if link.get("unresolved") else link.get("url")
                if link.get("unresolved"):
                    up["trade_unresolved"] = link.get("unresolved")
                out.append(up)
            return {"count": len(out), "upgrades": out}
        if name == "poe2_trade_search_link":
            return await build_trade_search_link(
                league=args.get("league"),
                category=args.get("category"),
                rarity=args.get("rarity"),
                name=args.get("name"),
                stats=args.get("stats") or None,
                min_pdps=args.get("min_pdps"),
                max_level=args.get("max_level"),
                max_price=args.get("max_price"),
                price_currency=args.get("price_currency"),
            )
        if name == "poe2_trade_price":
            if not trade_price.price_check_enabled():
                return {
                    "error": "price_check_disabled",
                    "message": "Live trade price check is turned off by default. Use poe2_trade_search_link instead.",
                }
            return await trade_price.price_check(
                league=args.get("league"),
                category=args.get("category"),
                rarity=args.get("rarity"),
                name=args.get("name"),
                stats=args.get("stats") or None,
                min_pdps=args.get("min_pdps"),
                max_level=args.get("max_level"),
                max_price=args.get("max_price"),
                price_currency=args.get("price_currency"),
            )
        return {"error": f"Unknown tool: {name}"}
    except Exception as exc:  # noqa: BLE001 - keep local loop resilient
        logger.warning("Local LLM tool %s failed: %s", name, exc)
        return {"error": "tool_failed", "message": str(exc)}


def _tool_call_index(tc: dict[str, Any], acc: dict[int, dict[str, Any]]) -> int:
    """Slot for one streamed tool-call delta.

    OpenAI streams fragments of each call under a stable integer ``index``. Some compatible servers
    send ``"index": null`` (which used to crash the turn) or omit it and send each call whole: a delta
    that carries a new ``id`` or a fresh function name then starts its own slot instead of being glued
    onto the previous call (``poe2_tree_searchpoe2_wiki_search``). A delta that repeats the previous
    call's name only starts a new slot once that call's arguments are complete JSON, because some
    servers repeat the name on every fragment of one call.
    """
    raw = tc.get("index")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    if not acc:
        return 0
    last = max(acc)
    prev = acc[last]
    fn = tc.get("function") or {}
    tc_id, prev_id = tc.get("id"), prev.get("id")
    if tc_id and prev_id:
        return last + 1 if tc_id != prev_id else last
    name, prev_name = fn.get("name"), prev["function"].get("name")
    if not (name and prev_name):
        return last
    if name != prev_name:
        return last + 1
    return last + 1 if _is_complete_json(prev["function"].get("arguments") or "") else last


def _is_complete_json(text: str) -> bool:
    if not text.strip():
        return False
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _is_tools_unsupported_error(status_code: int, body: str) -> bool:
    if status_code not in (400, 422):
        return False
    lower = (body or "").lower()
    return "tool" in lower and ("not support" in lower or "unsupported" in lower or "does not support" in lower)


def _extract_text_tool_calls(text: str, allowed_names: set[str]) -> list[dict[str, Any]]:
    """Parse fallback JSON tool calls emitted as plain text by some local models (e.g. Ollama qwen2.5-coder)."""
    stripped = (text or "").strip()
    if not stripped or not allowed_names:
        return []
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1]).strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return []
    try:
        parsed = json.loads(stripped)
        items = parsed if isinstance(parsed, list) else [parsed]
    except ValueError:
        # Handle newline-delimited JSON tool calls inside one fenced block (e.g. Ollama qwen2.5-coder).
        items = []
        for line in stripped.splitlines():
            ln = line.strip()
            if not ln:
                continue
            try:
                items.append(json.loads(ln))
            except ValueError:
                return []
        if not items:
            return []
    calls: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            return []
        # Some models wrap the call as {"function": {...}} or use "parameters" instead of "arguments",
        # and many emit the arguments as a JSON-encoded string.
        if isinstance(item.get("function"), dict) and "name" not in item:
            item = item["function"]
        name = item.get("name")
        args = item.get("arguments", item.get("parameters", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except ValueError:
                return []
        if not isinstance(name, str) or name not in allowed_names or not isinstance(args, dict):
            return []
        calls.append(
            {
                "id": f"text_call_{idx}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
        )
    return calls


def _could_be_text_tool_call(text: str) -> bool:
    """True while buffered streaming text might still turn out to be a JSON/fenced tool call."""
    s = text.lstrip()
    if not s:
        return True
    if s.startswith("{") or s.startswith("["):
        return True
    # Only a code fence can wrap a tool call; a reply that opens with inline `code` must stream normally.
    return s.startswith("```") or (len(s) < 3 and "```".startswith(s))


def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
    """Decode tool-call arguments that may arrive as a dict, a JSON string, or garbage."""
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _tool_signature(name: str, args: dict[str, Any]) -> tuple[str, str]:
    return (name, json.dumps(args, sort_keys=True, ensure_ascii=False))


async def run_ollama_turn(
    base_url: str,
    *,
    model: str,
    prompt: str = "",
    messages: list[dict[str, Any]] | None = None,
    api_key: str = "",
    timeout_seconds: int = 180,
    use_tools: bool = True,
    num_ctx: int = 32768,
    use_native_ollama: bool = False,
) -> AsyncGenerator[dict[str, Any], None]:
    """Stream one turn from Ollama (native ``/api/chat`` with ``num_ctx``) or an OpenAI-compatible server."""
    if not model:
        yield {
            "type": "_turn_error",
            "message": "No local model configured. Set OLLAMA_AUTO_MODEL or pick a model in Settings.",
            "streamed_any_delta": False,
        }
        return

    endpoint = (
        f"{_root_url(base_url)}/api/chat"
        if use_native_ollama
        else f"{normalize_base_url(base_url)}/chat/completions"
    )
    headers = _auth_headers(api_key)
    conversation: list[dict[str, Any]] = (
        list(messages) if messages else [{"role": "user", "content": prompt}]
    )

    tools = get_local_llm_tools() if use_tools else []
    allowed_tool_names = {t["function"]["name"] for t in tools}
    full_text_parts: list[str] = []
    tool_records: list[dict[str, Any]] = []
    seen_calls: set[tuple[str, str]] = set()
    streamed_any = False
    usage_totals = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}
    timeout = httpx.Timeout(timeout_seconds, connect=10.0)

    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            for round_idx in range(MAX_TOOL_ROUNDS + 1):
                if use_native_ollama:
                    payload: dict[str, Any] = {
                        "model": model,
                        "messages": conversation,
                        "stream": True,
                        "options": {"num_ctx": int(num_ctx)},
                    }
                else:
                    payload = {
                        "model": model,
                        "messages": conversation,
                        "stream": True,
                        "stream_options": {"include_usage": True},
                    }
                if tools and round_idx < MAX_TOOL_ROUNDS:
                    payload["tools"] = tools

                round_text: list[str] = []
                # Buffer leading text that looks like a JSON/fenced tool call so raw JSON never streams to UI.
                buffering = bool(tools and round_idx < MAX_TOOL_ROUNDS)
                pending_chunks: list[str] = []
                tool_calls_acc: dict[int, dict[str, Any]] = {}
                error_body = ""
                status_code = 0

                async with client.stream("POST", endpoint, json=payload) as resp:
                    status_code = resp.status_code
                    if status_code >= 400:
                        error_body = (await resp.aread()).decode("utf-8", errors="replace")
                    elif use_native_ollama:
                        async for line in resp.aiter_lines():
                            if not line:
                                continue
                            try:
                                chunk = json.loads(line)
                            except ValueError:
                                continue
                            if chunk.get("error"):
                                error_body = str(chunk["error"])
                                status_code = 500
                                break
                            if chunk.get("done"):
                                usage_totals["input_tokens"] += int(chunk.get("prompt_eval_count") or 0)
                                usage_totals["output_tokens"] += int(chunk.get("eval_count") or 0)
                            msg = chunk.get("message") or {}
                            content = msg.get("content") or ""
                            if content:
                                round_text.append(content)
                                if buffering:
                                    pending_chunks.append(content)
                                    if not _could_be_text_tool_call("".join(pending_chunks)):
                                        buffering = False
                                        flushed = "".join(pending_chunks)
                                        pending_chunks.clear()
                                        streamed_any = True
                                        full_text_parts.append(flushed)
                                        yield {"type": "token", "text": flushed}
                                else:
                                    streamed_any = True
                                    full_text_parts.append(content)
                                    yield {"type": "token", "text": content}
                            for tc in msg.get("tool_calls") or []:
                                fn = tc.get("function") or {}
                                raw_args = fn.get("arguments", {})
                                args_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args, ensure_ascii=False)
                                # Native Ollama sends complete calls (possibly spread over several chunks):
                                # always append, never reuse a key, or a later chunk overwrites an earlier call.
                                next_idx = len(tool_calls_acc)
                                tool_calls_acc[next_idx] = {
                                    "id": tc.get("id") or f"ollama_call_{next_idx}",
                                    "type": "function",
                                    "function": {"name": str(fn.get("name") or ""), "arguments": args_str},
                                }
                    else:
                        async for line in resp.aiter_lines():
                            if not line or not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data_str)
                            except ValueError:
                                continue

                            if isinstance(chunk.get("usage"), dict):
                                u = chunk["usage"]
                                usage_totals["input_tokens"] += int(u.get("prompt_tokens") or 0)
                                usage_totals["output_tokens"] += int(u.get("completion_tokens") or 0)
                                details = u.get("prompt_tokens_details") or {}
                                if isinstance(details, dict):
                                    usage_totals["cache_read_tokens"] += int(details.get("cached_tokens") or 0)

                            choices = chunk.get("choices") or []
                            if not choices:
                                continue
                            delta = choices[0].get("delta") or {}

                            content = delta.get("content")
                            if content:
                                round_text.append(content)
                                if buffering:
                                    pending_chunks.append(content)
                                    if not _could_be_text_tool_call("".join(pending_chunks)):
                                        buffering = False
                                        flushed = "".join(pending_chunks)
                                        pending_chunks.clear()
                                        streamed_any = True
                                        full_text_parts.append(flushed)
                                        yield {"type": "token", "text": flushed}
                                else:
                                    streamed_any = True
                                    full_text_parts.append(content)
                                    yield {"type": "token", "text": content}

                            for tc in delta.get("tool_calls") or []:
                                if not isinstance(tc, dict):
                                    continue
                                idx = _tool_call_index(tc, tool_calls_acc)
                                acc = tool_calls_acc.setdefault(
                                    idx,
                                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                                )
                                if tc.get("id"):
                                    acc["id"] = tc["id"]
                                fn = tc.get("function") or {}
                                # Some servers repeat the full name on every fragment: don't double it.
                                if fn.get("name") and acc["function"]["name"] != fn["name"]:
                                    acc["function"]["name"] += fn["name"]
                                if fn.get("arguments"):
                                    acc["function"]["arguments"] += fn["arguments"]

                if status_code >= 400:
                    # Gracefully retry once without tools when a local model lacks tool-calling support.
                    if tools and _is_tools_unsupported_error(status_code, error_body):
                        tools = []
                        yield {
                            "type": "status",
                            "tool": "ollama",
                            "label": f"{model} does not support native tools — answering with precomputed context...",
                        }
                        continue
                    yield {
                        "type": "_turn_error",
                        "message": f"Local LLM error ({status_code}): {error_body[:300]}",
                        "streamed_any_delta": streamed_any,
                        "tool_calls": tool_records,
                    }
                    return

                ordered_calls = [tool_calls_acc[k] for k in sorted(tool_calls_acc)]
                if not ordered_calls and tools and round_idx < MAX_TOOL_ROUNDS:
                    text_calls = _extract_text_tool_calls("".join(round_text), allowed_tool_names)
                    if text_calls:
                        ordered_calls = text_calls
                        # Discard buffered JSON tool-call text so it never reaches the user.
                        pending_chunks.clear()
                        round_text = []

                if not ordered_calls or round_idx >= MAX_TOOL_ROUNDS:
                    if pending_chunks:
                        flushed = "".join(pending_chunks)
                        pending_chunks.clear()
                        streamed_any = True
                        full_text_parts.append(flushed)
                        yield {"type": "token", "text": flushed}
                    break

                if use_native_ollama:
                    # Native /api/chat wants the calls echoed back (arguments as objects) so the model's
                    # chat template can see what it already ran; without them it tends to repeat calls.
                    conversation.append(
                        {
                            "role": "assistant",
                            "content": "".join(round_text),
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": c["function"]["name"],
                                        "arguments": _parse_tool_args(c["function"]["arguments"]),
                                    }
                                }
                                for c in ordered_calls
                            ],
                        }
                    )
                else:
                    conversation.append(
                        {
                            "role": "assistant",
                            "content": "".join(round_text) or None,
                            "tool_calls": ordered_calls,
                        }
                    )

                fresh_calls = 0
                for call in ordered_calls:
                    fn_name = call["function"]["name"]
                    parsed_args = _parse_tool_args(call["function"]["arguments"])
                    sig = _tool_signature(fn_name, parsed_args)
                    if sig in seen_calls:
                        result: Any = {
                            "error": "duplicate_call",
                            "message": "Already called with these exact arguments. Do NOT repeat it; answer the player now.",
                        }
                    else:
                        seen_calls.add(sig)
                        fresh_calls += 1
                        yield {"type": "status", "tool": fn_name, "label": f"Running {fn_name}..."}
                        result = await dispatch_local_tool(fn_name, parsed_args)
                        from app.debug_trace import make_tool_record

                        tool_records.append(make_tool_record(fn_name, parsed_args, result))

                    if use_native_ollama:
                        conversation.append({"role": "tool", "tool_name": fn_name, "content": _compact_json(result)})
                    else:
                        conversation.append(
                            {
                                "role": "tool",
                                "tool_call_id": call["id"] or fn_name,
                                "content": _compact_json(result),
                            }
                        )

                # Stop repetitive tool-call loops cleanly and force a plain-English final answer.
                if fresh_calls == 0 or round_idx == MAX_TOOL_ROUNDS - 1:
                    tools = []
                    conversation.append(
                        {
                            "role": "user",
                            "content": (
                                "Stop calling tools and do NOT output JSON. "
                                "Write a clear, helpful answer for the player using the build context and tool results above."
                            ),
                        }
                    )

    except (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPError, OSError) as exc:
        yield {
            "type": "_turn_error",
            "message": f"Could not reach local LLM at {normalize_base_url(base_url)}: {exc}",
            "streamed_any_delta": streamed_any,
            "tool_calls": tool_records,
        }
        return

    yield {
        "type": "_turn_result",
        "conversation_id": "",
        "response": "".join(full_text_parts),
        "usage": usage_totals,
        "streamed_any_delta": streamed_any,
        "tool_calls": tool_records,
    }
