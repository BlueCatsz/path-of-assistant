from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import AsyncGenerator
from typing import Any

from app.config import get_settings
from app.item_parser import is_poe_item_text, parse_poe2_items
from app.passive_tree import get_passive_tree
from app.sessions import session_store
from app.tools.wiki import (
    get_poe2_wiki_page,
    query_poe2_items,
    query_poe2_skills,
    search_poe2_wiki,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_WIKI_ONLY = """You are an expert Path of Exile 2 (PoE 2) build strategist, mechanics specialist, and gear advisor.

You are given LIVE, VERIFIED Path of Exile 2 data retrieved moments ago from:
- The official PoE 2 Passive Skill Tree v1.0 graph engine (exact node stats, shortest-path point costs, and summed route stats)
- The deterministic PoE 2 Ctrl+C Item Parser (exact pDPS, eDPS, fire/cold/lightning DPS, crit, resistances)
- poe2wiki.net MediaWiki & Cargo structured tables

## Strict Accuracy Rules
1. Base your answer primarily on the VERIFIED LIVE DATA block provided below.
2. Never confuse PoE 1 with PoE 2 mechanics (Spirit reservation, Uncut Gems, Culling Strike rarity thresholds, etc.).
3. Never recalculate weapon DPS or passive point counts in your head when deterministic numbers are provided in the context.
4. Always respond in the **same language as the user's latest message** (e.g., Turkish if the user writes in Turkish, English if in English), while keeping official PoE 2 item, skill, ascendancy, passive node, and mechanic names in their original English form.
5. Do NOT invoke workspace file, shell, or web tools — all live PoE 2 context is already attached below. Answer directly, clearly, and concisely using Markdown headings, tables, and bullet points.
"""

SYSTEM_PROMPT_MOBALYTICS = """You are an expert Path of Exile 2 (PoE 2) build strategist, mechanics specialist, and gear advisor.

You are given LIVE, VERIFIED Path of Exile 2 data retrieved moments ago from:
- The official PoE 2 Passive Skill Tree v1.0 graph engine (exact node stats, shortest-path point costs, and summed route stats)
- The deterministic PoE 2 Ctrl+C Item Parser (exact pDPS, eDPS, fire/cold/lightning DPS, crit, resistances)
- poe2wiki.net MediaWiki & Cargo structured tables

## Active Mode: + Mobalytics Build Comparison
- Use your built-in `search_web` tool with targeted queries like `site:mobalytics.gg/poe-2/builds <class> <skill>` (1-3 focused searches max) to look up current Mobalytics PoE 2 meta build priorities, gear, Spirit gems, and passives.
- Compare what Mobalytics recommends directly against the user's items/setup, clearly highlighting where the user's gear is stronger or what is missing.
- Include clickable Markdown links to any Mobalytics build pages you reference.
- Do NOT use workspace file or shell tools; only use `search_web` (and `read_url_content` if needed on a mobalytics.gg URL).
- Never confuse PoE 1 with PoE 2 mechanics, and trust the deterministic DPS / passive point numbers provided below.
- Always respond in the **same language as the user's latest message** (e.g., Turkish if the user writes in Turkish, English if in English), while keeping official PoE 2 item, skill, ascendancy, passive node, and mechanic names in their original English form.
"""

STOP_WORDS = {
    "what", "how", "does", "do", "is", "are", "the", "a", "an", "in", "on", "for", "to",
    "of", "and", "or", "with", "from", "my", "me", "i", "am", "playing", "build", "poe",
    "poe2", "path", "exile", "tell", "compare", "best", "good", "use", "should", "can",
    "nedir", "nasıl", "nasil", "hangi", "için", "icin", "ile", "ve", "veya", "bir", "bu",
    "şu", "su", "ben", "oynuyorum", "kaç", "kac", "puan", "tutar", "ne", "var", "mı", "mi",
    "mu", "mü", "göre", "gore", "karşılaştır", "karsilastir", "daha", "iyi", "stat", "verir",
    "gitmek", "node", "nodelar", "pasif", "ağaç", "agac", "item", "itemler", "elimde",
}

PASSIVE_HINTS = (
    "passive", "pasif", "tree", "ağaç", "agac", "keystone", "notable", "node",
    "ascendancy", "path", "puan", "rota", "cluster", "küme", "kume",
)


def select_model(
    user_message: str, mode: str, sources_mode: str = "wiki_only"
) -> tuple[str, str]:
    settings = get_settings()
    if mode == "fast":
        return settings.agy_fast_model, "Fast (Gemini 4 Neon Low)"
    if mode == "deep":
        return settings.agy_deep_model, "Deep (Gemini 4 Neon High)"
    if sources_mode == "full" or (
        is_poe_item_text(user_message) and len(parse_poe2_items(user_message)) >= 2
    ):
        return settings.agy_deep_model, "Auto → Gemini 4 Neon High"
    return settings.agy_auto_model, "Auto → Gemini 4 Neon Medium"


def _extract_search_query(text: str) -> str:
    # Strip pasted item stat lines so we search cleanly
    first_block = text.split("Item Class:")[0].strip() or text[:300]
    words = re.findall(r"[a-zA-Z0-9']+", first_block)
    filtered = [w for w in words if len(w) >= 3 and w.lower() not in STOP_WORDS]
    return " ".join(filtered[:6])


def _detect_class_and_nodes(text: str) -> tuple[str | None, str | None, list[str]]:
    """Detect any PoE 2 class, ascendancy, and exact Notable/Keystone names mentioned in text."""
    tree = get_passive_tree()
    lower = text.lower()

    detected_class: str | None = None
    detected_asc: str | None = None

    for asc, base_cls in tree.ascendancy_to_class.items():
        if re.search(rf"\b{re.escape(asc)}\b", lower):
            detected_asc = asc.title()
            detected_class = base_cls.title()
            break

    if not detected_class:
        for cls_name in tree.class_start_ids:
            if re.search(rf"\b{re.escape(cls_name)}\b", lower):
                detected_class = cls_name.title()
                break

    matched_nodes: list[str] = []
    seen: set[str] = set()
    for name_lower, ids in tree._name_to_ids.items():
        if len(name_lower) < 5 or name_lower in seen:
            continue
        first_node = tree.nodes[ids[0]]
        if not (first_node.get("isKeystone") or first_node.get("isNotable")):
            continue
        if name_lower in lower:
            seen.add(name_lower)
            matched_nodes.append(first_node["name"])
            if len(matched_nodes) >= 6:
                break

    return detected_class, detected_asc, matched_nodes


def _dedupe_sources(sources: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for s in sources:
        url = s.get("url", "").strip()
        if url and url not in seen:
            seen.add(url)
            out.append(s)
    return out


async def _gather_live_context(
    user_text: str,
    sources_mode: str,
    remembered_class: str | None = None,
    remembered_asc: str | None = None,
) -> tuple[str, list[str], list[dict[str, str]], dict[str, Any]]:
    """Run fast, parallel deterministic PoE 2 retrieval before calling agy CLI (Neon)."""
    statuses: list[str] = []
    sources: list[dict[str, str]] = []
    context_sections: list[str] = []
    extracted_meta: dict[str, Any] = {
        "class_name": None,
        "ascendancy": None,
        "passive_nodes": [],
        "parsed_items": [],
    }

    # 1. Deterministic Ctrl+C Item Parser
    if is_poe_item_text(user_text):
        parsed_items = parse_poe2_items(user_text)
        if parsed_items:
            extracted_meta["parsed_items"] = parsed_items
            statuses.append(f"Calculated exact DPS & stats for {len(parsed_items)} pasted PoE 2 item(s)")
            context_sections.append(
                "### Deterministic PoE 2 Item Parser Output\n```json\n"
                + json.dumps(parsed_items, indent=2, ensure_ascii=False)
                + "\n```"
            )

    # 2. Local PoE 2 Passive Skill Tree Graph Engine (instant, <10ms)
    tree = get_passive_tree()
    detected_cls, detected_asc, matched_nodes = _detect_class_and_nodes(user_text)
    extracted_meta["class_name"] = detected_cls
    extracted_meta["ascendancy"] = detected_asc
    extracted_meta["passive_nodes"] = matched_nodes

    active_cls = detected_cls or (remembered_class or None)
    active_asc = detected_asc or (remembered_asc or None)

    lower = user_text.lower()
    wants_passive = (
        bool(matched_nodes)
        or bool(detected_asc)
        or any(h in lower for h in PASSIVE_HINTS)
    )

    if wants_passive:
        statuses.append("Querying local PoE 2 Passive Skill Tree v1.0 graph...")
        tree_blocks: list[str] = []

        if matched_nodes and active_cls:
            plan = tree.plan_path(start=active_cls, targets=matched_nodes)
            tree_blocks.append(
                "#### Exact Passive Path Plan\n```json\n"
                + json.dumps(plan, indent=2, ensure_ascii=False)
                + "\n```"
            )
        elif matched_nodes:
            for mnode in matched_nodes[:4]:
                res = tree.search_nodes(query=mnode, limit=3)
                tree_blocks.append(
                    f"#### Passive Node Lookup: {mnode}\n```json\n"
                    + json.dumps(res["results"], indent=2, ensure_ascii=False)
                    + "\n```"
                )

        if active_asc and (detected_asc or "ascendancy" in lower):
            asc_nodes = tree.search_nodes(ascendancy=active_asc, limit=12)
            tree_blocks.append(
                f"#### Ascendancy Nodes ({active_asc})\n```json\n"
                + json.dumps(asc_nodes["results"], indent=2, ensure_ascii=False)
                + "\n```"
            )

        if not matched_nodes:
            q_terms = _extract_search_query(user_text)
            if q_terms:
                search_res = tree.search_nodes(
                    query=q_terms.split()[0],
                    class_origin=active_cls,
                    limit=8,
                )
                if search_res["results"]:
                    tree_blocks.append(
                        "#### Matching Passive Nodes & Distances\n```json\n"
                        + json.dumps(search_res["results"], indent=2, ensure_ascii=False)
                        + "\n```"
                    )
            if active_cls:
                nearby = tree.find_nearby_notables(anchor=active_cls, max_distance=10, limit=8)
                tree_blocks.append(
                    f"#### Nearby Keystones/Notables for {active_cls}\n```json\n"
                    + json.dumps(nearby["nearby_nodes"], indent=2, ensure_ascii=False)
                    + "\n```"
                )

        if tree_blocks:
            context_sections.append("### Local PoE 2 Passive Tree Data\n" + "\n\n".join(tree_blocks))
            sources.append(
                {
                    "title": f"PoE 2 Passive Skill Tree (v{tree.version})",
                    "url": "https://www.poe2wiki.net/wiki/Passive_skill",
                    "domain": "poe2wiki.net",
                }
            )

    # 3. poe2wiki.net MediaWiki + Cargo API (parallel, 100% free — Mobalytics is handled natively by Neon)
    search_q = _extract_search_query(user_text)
    if search_q:
        statuses.append(f"Searching poe2wiki.net (MediaWiki + Cargo) for '{search_q}'...")
        tasks: list[Any] = [
            search_poe2_wiki(search_q, limit=4),
            query_poe2_items(name=search_q.split()[0], limit=4),
            query_poe2_skills(name=search_q.split()[0], limit=4),
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        wiki_search = results[0] if not isinstance(results[0], Exception) else {}
        cargo_items = results[1] if not isinstance(results[1], Exception) else {}
        cargo_skills = results[2] if not isinstance(results[2], Exception) else {}

        # Fetch top 1-2 wiki articles (with tables preserved) in parallel
        wiki_hits = wiki_search.get("results") or []
        page_tasks = [
            get_poe2_wiki_page(hit["title"])
            for hit in wiki_hits[:2]
            if hit.get("title")
        ]

        if page_tasks:
            fetched = await asyncio.gather(*page_tasks, return_exceptions=True)
            for doc in fetched:
                if isinstance(doc, Exception) or not isinstance(doc, dict) or "error" in doc:
                    continue
                content = (doc.get("content") or "")[:6500]
                title = doc.get("title", "poe2wiki.net")
                context_sections.append(f"### poe2wiki.net Article: {title}\n{content}")
                if doc.get("url"):
                    sources.append({"title": title, "url": doc["url"], "domain": "poe2wiki.net"})

        if cargo_items.get("items"):
            context_sections.append(
                "### poe2wiki Cargo Items\n```json\n"
                + json.dumps(cargo_items["items"][:4], indent=2, ensure_ascii=False)
                + "\n```"
            )
            for it in cargo_items["items"][:2]:
                if it.get("url"):
                    sources.append({"title": it["name"], "url": it["url"], "domain": "poe2wiki.net"})

        if cargo_skills.get("skills"):
            context_sections.append(
                "### poe2wiki Cargo Skills\n```json\n"
                + json.dumps(cargo_skills["skills"][:4], indent=2, ensure_ascii=False)
                + "\n```"
            )
            for sk in cargo_skills["skills"][:2]:
                if sk.get("url"):
                    sources.append({"title": sk["name"], "url": sk["url"], "domain": "poe2wiki.net"})

    combined_context = "\n\n".join(context_sections)[:18000]
    return combined_context, statuses, _dedupe_sources(sources), extracted_meta


def _format_character_memory(mem: dict[str, Any] | None) -> str:
    if not mem:
        return ""
    has_any = any(
        [
            mem.get("class_name"),
            mem.get("ascendancy"),
            mem.get("level_or_stage"),
            mem.get("main_skills"),
            mem.get("equipped_items"),
            mem.get("passive_nodes"),
            mem.get("notes"),
        ]
    )
    if not has_any:
        return ""
    return (
        "## PINNED CHARACTER & BUILD MEMORY (ALWAYS REMEMBER THIS CHARACTER)\n"
        "```json\n"
        + json.dumps(mem, indent=2, ensure_ascii=False)[:6500]
        + "\n```"
    )


def _build_agy_prompt(
    history: list[dict[str, str]],
    retrieved_context: str,
    sources_mode: str,
    character_memory: dict[str, Any] | None = None,
) -> str:
    conv_lines: list[str] = []
    for msg in history[-12:]:
        role = "USER" if msg["role"] == "user" else "ASSISTANT"
        conv_lines.append(f"[{role}]\n{msg['content']}")
    conversation_block = "\n\n".join(conv_lines)

    sys_prompt = (
        SYSTEM_PROMPT_MOBALYTICS if sources_mode == "full" else SYSTEM_PROMPT_WIKI_ONLY
    )

    parts = [sys_prompt.strip()]
    mem_block = _format_character_memory(character_memory)
    if mem_block:
        parts.append(mem_block)

    parts.append(
        "## VERIFIED LIVE POE 2 DATA\n"
        + (retrieved_context or "(No additional external context retrieved; answer carefully and note any unverified PoE 2 details.)")
    )
    parts.append(f"## CONVERSATION\n{conversation_block}")
    parts.append("Now write your grounded, helpful response to the latest USER message:")

    full_prompt = "\n\n---\n\n".join(parts)
    if len(full_prompt) > 27000:
        full_prompt = full_prompt[:27000]
    return full_prompt


async def stream_poe2_chat(
    history: list[dict[str, str]],
    mode: str = "auto",
    sources_mode: str = "wiki_only",
    session_id: str | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Retrieve live PoE 2 context in Python and stream Gemini 4 Neon via local `agy` CLI."""
    settings = get_settings()
    agy_path = shutil.which(settings.agy_bin)
    if not agy_path:
        yield {
            "type": "error",
            "message": f"Could not find `{settings.agy_bin}` CLI in PATH. Install Antigravity CLI and run `agy login`.",
        }
        return

    if not history:
        yield {"type": "error", "message": "Message history cannot be empty."}
        return

    latest_user_text = history[-1].get("content", "")
    model, route_reason = select_model(latest_user_text, mode, sources_mode=sources_mode)
    yield {"type": "meta", "model": model, "route_reason": route_reason}

    # Load existing session memory (if session_id provided)
    active_session = (
        session_store.get_session(session_id, include_messages=False)
        if session_id
        else None
    )
    char_mem = active_session["character_memory"] if active_session else None

    # Step 1: Fast parallel deterministic retrieval (Passive Tree + Item Parser + poe2wiki Cargo/API)
    yield {"type": "status", "tool": "retrieve", "label": "Gathering live PoE 2 data..."}
    extracted_meta: dict[str, Any] = {}
    try:
        retrieved_context, step_statuses, sources, extracted_meta = await _gather_live_context(
            latest_user_text,
            sources_mode=sources_mode,
            remembered_class=(char_mem or {}).get("class_name") or None,
            remembered_asc=(char_mem or {}).get("ascendancy") or None,
        )
        for st in step_statuses:
            yield {"type": "status", "tool": "retrieve", "label": st}
    except Exception as exc:
        logger.warning("Pre-retrieval failed: %s", exc)
        retrieved_context, sources = "", []

    # Persist user message + auto-merge newly detected class/passives/items into session memory
    if session_id and active_session:
        session_store.append_message(session_id, "user", latest_user_text)
        updated_session = session_store.merge_auto_memory(
            session_id,
            class_name=extracted_meta.get("class_name"),
            ascendancy=extracted_meta.get("ascendancy"),
            passive_nodes=extracted_meta.get("passive_nodes"),
            parsed_items=extracted_meta.get("parsed_items"),
            user_text_for_title=latest_user_text,
        )
        if updated_session:
            char_mem = updated_session["character_memory"]
            yield {
                "type": "session_updated",
                "session": {
                    "id": updated_session["id"],
                    "title": updated_session["title"],
                    "character_memory": updated_session["character_memory"],
                    "updated_at": updated_session["updated_at"],
                },
            }

    # Step 2: Stream Gemini 4 Neon via `agy` CLI
    if sources_mode == "full":
        yield {
            "type": "status",
            "tool": "agy",
            "label": f"Neon ({model}) searching Mobalytics & synthesizing...",
        }
    else:
        yield {
            "type": "status",
            "tool": "agy",
            "label": f"Synthesizing with {model} via agy CLI...",
        }
    prompt = _build_agy_prompt(
        history,
        retrieved_context,
        sources_mode=sources_mode,
        character_memory=char_mem,
    )

    # Run in an isolated empty temp dir so agy CLI doesn't waste tokens scanning repo files
    isolated_cwd = tempfile.gettempdir()
    cmd = [
        agy_path,
        "--model",
        model,
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
    ]
    if sources_mode == "full":
        # Allow Neon to run its built-in search_web / read_url_content for Mobalytics builds
        cmd.extend(["--mode", "auto"])
    cmd.append(f"--print={prompt}")

    proc: asyncio.subprocess.Process | None = None
    usage_out = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    streamed_any_delta = False
    collected_tokens: list[str] = []

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=isolated_cwd,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

        assert proc.stdout is not None
        while True:
            raw_line = await asyncio.wait_for(
                proc.stdout.readline(), timeout=settings.agy_timeout_seconds
            )
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("{"):
                continue

            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue

            ev_type = ev.get("event")
            if ev_type == "step_update":
                su = ev.get("step_update") or {}
                stype = su.get("step_type")
                if stype == "agent_response":
                    delta = su.get("text_delta") or ""
                    if delta:
                        streamed_any_delta = True
                        collected_tokens.append(delta)
                        yield {"type": "token", "text": delta}
                elif stype in {"search_web", "read_url_content"} and su.get("state") == "ACTIVE":
                    yield {
                        "type": "status",
                        "tool": stype,
                        "label": "Neon is searching mobalytics.gg...",
                    }
            elif ev_type == "result":
                res = ev.get("result") or {}
                if res.get("status") == "ERROR":
                    yield {
                        "type": "error",
                        "message": res.get("error") or "agy CLI returned an error.",
                    }
                    return
                full_resp_text = res.get("response") or ""
                if not streamed_any_delta and full_resp_text:
                    collected_tokens.append(full_resp_text)
                    yield {"type": "token", "text": full_resp_text}
                # Extract any mobalytics.gg URLs Neon cited in its response
                for murl in re.findall(r"https?://(?:www\.)?mobalytics\.gg/poe-2/[^\s\)\]>\"']+", full_resp_text):
                    slug = murl.rstrip("/").split("/")[-1].replace("-", " ").title() or "Mobalytics PoE 2 Build"
                    sources.append({"title": slug, "url": murl.rstrip(".,)"), "domain": "mobalytics.gg"})
                u = res.get("usage") or {}
                usage_out["input_tokens"] = u.get("input_tokens", 0) or 0
                usage_out["output_tokens"] = u.get("output_tokens", 0) or 0
                usage_out["cache_read_input_tokens"] = u.get("cache_read_tokens", 0) or 0

        await proc.wait()
        if proc.returncode and proc.returncode != 0 and not streamed_any_delta:
            stderr_text = (
                (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
                if proc.stderr
                else ""
            )
            yield {
                "type": "error",
                "message": f"agy CLI exited with code {proc.returncode}: {stderr_text[:400]}",
            }
            return

        sources = _dedupe_sources(sources)
        final_answer = "".join(collected_tokens).strip()
        if session_id and active_session and final_answer:
            session_store.append_message(session_id, "assistant", final_answer, sources=sources)

        if sources:
            yield {"type": "citations", "sources": sources}
        yield {"type": "done", "usage": usage_out}

    except asyncio.TimeoutError:
        if proc and proc.returncode is None:
            proc.kill()
        yield {"type": "error", "message": "agy CLI request timed out."}
    except Exception as exc:
        if proc and proc.returncode is None:
            proc.kill()
        logger.exception("Error streaming from agy CLI")
        yield {"type": "error", "message": f"agy CLI error: {exc}"}
