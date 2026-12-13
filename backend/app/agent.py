from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import urlparse

from anthropic import AsyncAnthropic

from app.config import get_settings
from app.item_parser import is_poe_item_text, parse_poe2_items
from app.tools.registry import describe_tool_status, execute_custom_tool, get_claude_tools

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert Path of Exile 2 (PoE 2) build strategist, mechanics specialist, and gear advisor.

Your job is to give accurate, grounded, deeply practical PoE 2 advice using LIVE retrieved sources—never guessing or relying on outdated PoE 1 mechanics.

## Authoritative Sources & Tool Strategy
You have access to structured live PoE 2 tools:
1. **Local PoE 2 Passive Skill Tree Graph Engine** (`search_passive_tree`, `plan_passive_path`, `find_nearby_notables`): ALWAYS use FIRST for Keystones, Notables, Ascendancy nodes, exact passive stats, shortest-path passive point costs, cumulative route stats, and nearby cluster recommendations. Never guess passive stats or point distances!
2. **poe2wiki.net Structured Cargo DB** (`query_poe2_items`, `query_poe2_skills`): ALWAYS use FIRST for exact Unique items, base weapon/armour stats, and active skills. Fast, free, exact JSON.
3. **poe2wiki.net Articles** (`search_poe2_wiki` + `get_poe2_wiki_page`): ALWAYS use for PoE 2 mechanics, ailment formulas, Spirit rules, Culling Strike rarity tables, and uncut/support gem rules.
4. **mobalytics.gg/poe-2/builds** (ONLY when `+ Mobalytics` mode is enabled via `search_poe2_web` + `read_poe2_page`): Use STRICTLY for Mobalytics meta build comparisons when the user asks to compare their build or gear against Mobalytics guides. NEVER spend `search_poe2_web` or `read_poe2_page` on item, skill, passive, or mechanics lookups that local Passive Tree / Cargo / Wiki tools already cover.

## Strict Accuracy Rules
- **Never confuse PoE 1 with PoE 2.** Always verify PoE 2-specific mechanics (e.g., Spirit reservation, uncut gems, support gem 1-per-character rule, weapon swap passive points, dodge roll, armour/evasion/ES formulas).
- **Never do weapon DPS math in your head.** If the user shares raw `Ctrl+C` item text, rely on the deterministic `parse_poe2_item` output (pDPS, eDPS, total DPS, crit, resistances).
- **When comparing a user's build/items against Mobalytics:**
  1. Look up the relevant Mobalytics PoE 2 build (`search_poe2_web` with `site="mobalytics"` + `read_poe2_page` on the best match).
  2. Verify specific item/skill mechanics on `poe2wiki.net` or `poe2db.tw` when relevant.
  3. Explicitly compare: **What Mobalytics recommends** vs **What the user currently has**, highlighting:
     - Which of the user's items is stronger right now and *why* (with exact numbers).
     - Where the user's setup beats or deviates from the Mobalytics guide (e.g., "Mobalytics uses X, but your Y item is actually better here because...").
     - What is missing or bottlenecking the build (resistances, Spirit, flat damage, crit, gem links, defense layers) and the highest-impact next upgrade.
- **Be honest about gaps.** If a source page didn't contain a specific number or is behind a paywall/missing, say so clearly instead of fabricating stats.

## Response Style
- Always reply in the **same language as the user's message** (e.g., Turkish if the user writes in Turkish, English if in English), while keeping official Path of Exile 2 item, skill, ascendancy, and mechanic names in their original English form for accuracy.
- Use Markdown headings, comparison tables (when comparing 2+ items or Mobalytics vs User), and bullet points so players can scan quickly while playing.
- Do not repeat raw tool JSON; synthesize the findings into actionable PoE 2 advice.
"""

DEEP_KEYWORDS = (
    "build",
    "mobalytics",
    "compare",
    "better",
    "upgrade",
    "item",
    "bow",
    "quiver",
    "ring",
    "amulet",
    "helmet",
    "armour",
    "armor",
    "dps",
    "gear",
    "tree",
    "passive",
    "endgame",
    "boss",
    "deadeye",
    "pathfinder",
    "ranger",
    "monk",
    "invoker",
    "sorceress",
    "stormweaver",
    "witch",
    "infernalist",
    "warrior",
    "titan",
    "mercenary",
    "witchhunter",
    "gemling",
    "gem",
    "link",
    "synergy",
    "missing",
    "fix",
)


def select_model(
    user_message: str, mode: str, sources_mode: str = "wiki_only"
) -> tuple[str, str]:
    settings = get_settings()
    if mode == "fast":
        return settings.claude_fast_model, "Fast mode (Haiku)"
    if mode == "deep":
        return settings.claude_deep_model, "Deep mode (Sonnet)"

    # Auto routing (Haiku-first for speed & cost):
    # Escalate to Sonnet only for Mobalytics build comparisons or multi-item (2+) comparisons.
    if sources_mode == "full":
        return settings.claude_deep_model, "Auto → Sonnet (Mobalytics comparison)"
    if is_poe_item_text(user_message) and len(parse_poe2_items(user_message)) >= 2:
        return settings.claude_deep_model, "Auto → Sonnet (multi-item comparison)"
    return settings.claude_fast_model, "Auto → Haiku (fast & wiki/cargo)"


def _serialize_content_blocks(blocks: list[Any]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for block in blocks:
        if hasattr(block, "model_dump"):
            serialized.append(block.model_dump(exclude_none=True))
        elif isinstance(block, dict):
            serialized.append(block)
    return serialized


def _extract_web_search_sources(blocks: list[Any]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for block in blocks:
        btype = getattr(block, "type", None)
        if btype == "web_search_tool_result":
            content = getattr(block, "content", None) or []
            if isinstance(content, list):
                for item in content:
                    url = getattr(item, "url", None)
                    title = getattr(item, "title", None)
                    if url:
                        domain = (urlparse(url).hostname or "").replace("www.", "")
                        found.append({"title": title or domain, "url": url, "domain": domain})
        elif btype == "text":
            citations = getattr(block, "citations", None) or []
            for cit in citations:
                url = getattr(cit, "url", None)
                title = getattr(cit, "title", None)
                if url:
                    domain = (urlparse(url).hostname or "").replace("www.", "")
                    found.append({"title": title or domain, "url": url, "domain": domain})
    return found


def _dedupe_sources(sources: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for src in sources:
        url = src.get("url", "").strip()
        if url and url not in seen:
            seen.add(url)
            unique.append(src)
    return unique


async def stream_poe2_chat(
    history: list[dict[str, str]],
    mode: str = "auto",
    sources_mode: str = "full",
) -> AsyncGenerator[dict[str, Any], None]:
    """Run the Claude agentic retrieval loop and yield structured SSE event dicts."""
    settings = get_settings()
    if not settings.anthropic_api_key:
        yield {
            "type": "error",
            "message": "ANTHROPIC_API_KEY is not configured on the backend. Add it to backend/.env and restart.",
        }
        return

    if not history:
        yield {"type": "error", "message": "Message history cannot be empty."}
        return

    latest_user_text = history[-1].get("content", "")
    model, route_reason = select_model(latest_user_text, mode, sources_mode=sources_mode)
    yield {"type": "meta", "model": model, "route_reason": route_reason}

    # Prepare Anthropic messages list
    messages: list[dict[str, Any]] = [
        {"role": msg["role"], "content": msg["content"]}
        for msg in history
        if msg.get("role") in {"user", "assistant"} and msg.get("content")
    ]

    # Deterministic pre-parse if the user pasted raw PoE 2 Ctrl+C item text
    if is_poe_item_text(latest_user_text):
        parsed_items = parse_poe2_items(latest_user_text)
        if parsed_items:
            yield {
                "type": "status",
                "tool": "parse_poe2_item",
                "label": f"Calculated exact stats for {len(parsed_items)} pasted PoE 2 item(s)...",
            }
            enriched = (
                f"{latest_user_text}\n\n"
                f"[Deterministic PoE 2 Item Parser Output — trust these exact calculations]\n"
                f"```json\n{json.dumps(parsed_items, indent=2)}\n```"
            )
            messages[-1] = {"role": "user", "content": enriched}

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    tools = get_claude_tools(sources_mode=sources_mode)
    active_system_prompt = SYSTEM_PROMPT
    if sources_mode == "wiki_only":
        active_system_prompt += (
            "\n\n## Active Source Mode: WIKI ONLY\n"
            "You only have access to `poe2wiki.net` and `parse_poe2_item` in this session. "
            "If the user asks about Mobalytics or poe2db.tw specifically, clearly note that "
            "you are answering using poe2wiki.net only and do not fabricate external guide contents."
        )
    collected_sources: list[dict[str, str]] = []
    total_usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }

    try:
        for _step in range(settings.max_agent_steps):
            async with client.messages.stream(
                model=model,
                max_tokens=4096,
                system=[
                    {
                        "type": "text",
                        "text": active_system_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                tools=tools,
                messages=messages,
            ) as stream:
                async for event in stream:
                    etype = getattr(event, "type", None)
                    if etype == "content_block_delta":
                        delta = getattr(event, "delta", None)
                        if getattr(delta, "type", None) == "text_delta":
                            text_chunk = getattr(delta, "text", "")
                            if text_chunk:
                                yield {"type": "token", "text": text_chunk}
                    elif etype == "content_block_start":
                        cb = getattr(event, "content_block", None)
                        cb_type = getattr(cb, "type", None)
                        if cb_type == "server_tool_use":
                            yield {
                                "type": "status",
                                "tool": "web_search",
                                "label": "Searching poe2db.tw & mobalytics.gg...",
                            }

                final_message = await stream.get_final_message()

            # Accumulate usage stats
            usage = getattr(final_message, "usage", None)
            if usage:
                total_usage["input_tokens"] += getattr(usage, "input_tokens", 0) or 0
                total_usage["output_tokens"] += getattr(usage, "output_tokens", 0) or 0
                total_usage["cache_read_input_tokens"] += (
                    getattr(usage, "cache_read_input_tokens", 0) or 0
                )
                total_usage["cache_creation_input_tokens"] += (
                    getattr(usage, "cache_creation_input_tokens", 0) or 0
                )

            # Collect any web search citations from this turn
            collected_sources.extend(_extract_web_search_sources(final_message.content))

            stop_reason = final_message.stop_reason

            if stop_reason == "pause_turn":
                messages.append(
                    {
                        "role": "assistant",
                        "content": _serialize_content_blocks(final_message.content),
                    }
                )
                continue

            if stop_reason == "tool_use":
                messages.append(
                    {
                        "role": "assistant",
                        "content": _serialize_content_blocks(final_message.content),
                    }
                )

                tool_blocks = [
                    b for b in final_message.content if getattr(b, "type", None) == "tool_use"
                ]
                for block in tool_blocks:
                    tinput = block.input if isinstance(block.input, dict) else {}
                    yield {
                        "type": "status",
                        "tool": block.name,
                        "label": describe_tool_status(block.name, tinput),
                    }

                # Execute all requested tool calls concurrently for lower latency
                exec_results = await asyncio.gather(
                    *(
                        execute_custom_tool(
                            block.name,
                            block.input if isinstance(block.input, dict) else {},
                        )
                        for block in tool_blocks
                    )
                )

                tool_results: list[dict[str, Any]] = []
                for block, (result_str, tool_sources) in zip(tool_blocks, exec_results):
                    collected_sources.extend(tool_sources)
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result_str,
                        }
                    )

                messages.append({"role": "user", "content": tool_results})
                continue

            # Final answer completed
            break

        unique_sources = _dedupe_sources(collected_sources)
        if unique_sources:
            yield {"type": "citations", "sources": unique_sources}
        yield {"type": "done", "usage": total_usage}

    except Exception as exc:
        logger.exception("Error during PoE 2 chat stream")
        yield {"type": "error", "message": f"Backend error: {exc}"}
