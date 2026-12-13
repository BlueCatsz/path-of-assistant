from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.config import get_settings
from app.item_parser import is_poe_item_text, parse_poe2_items
from app.passive_tree import get_passive_tree
from app.sessions import session_store

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent
PYTHON_EXE = str(BACKEND_DIR / ".venv" / "Scripts" / "python.exe")

BASE_SYSTEM_PROMPT = """You are an expert Path of Exile 2 (PoE 2) build strategist, mechanics specialist, and gear advisor.

## Your Live PoE 2 Tools (Use Them Autonomously!)
You have FULL multi-turn tool access — NEVER guess or say "I don't have data" without searching first!

1. **Deterministic PoE 2 Local CLI (`run_command`)** — working directory is already `backend/`. Run with `{python_exe} scripts/poe2_tool.py ...`:
   - `tree-search --query "<keywords>" [--type keystone|notable|ascendancy|all] [--class-origin Ranger]` → Search all 5,422 PoE 2 v1.0 passive nodes with exact stats & point distance.
   - `tree-path --start <ClassOrNode> --targets "<Node1>" "<Node2>"` → Exact BFS shortest-path passive point cost + summed route stats.
   - `tree-nearby --anchor <ClassOrNode> --max-distance 8 [--filter "<stat>"]` → Closest Keystones & Notables.
   - `wiki-search "<english query>"` / `wiki-page "<exact title>"` → Official `poe2wiki.net` MediaWiki API (preserves stat tables!).
   - `items --name "<name>" [--item-class Bow] [--rarity Unique] [--stat Spirit]` → `poe2wiki.net` Cargo structured item DB.
   - `skills --name "<name>"` → `poe2wiki.net` Cargo structured skill DB.

2. **Live Web Search (`search_web` & `read_url_content`)**:
   - Use `search_web` for **latest patch notes, current league mechanics (e.g. 1.0.0 Conquerors of Wraeclast), recent buffs/nerfs, and anything not found in `poe2_tool.py`**.
   - Prefer authoritative sources: `poe2wiki.net`, `pathofexile.com`, `poe2db.tw`{mobalytics_hint}.
   - If the user asks in Turkish, translate your search queries into **English** PoE 2 terms!

## Strict Rules
- NEVER modify, create, or delete any files. Only read/query data using `poe2_tool.py`, `search_web`, and `read_url_content`.
- Never confuse PoE 1 with PoE 2 mechanics.
- Trust deterministic DPS numbers and passive path point totals from `poe2_tool.py` / the Item Parser — never redo weapon DPS math mentally.
- Always respond in the **same language as the user's latest message** (Turkish if they write in Turkish, English if in English), keeping official PoE 2 item, skill, ascendancy, passive node, and league names in English.
- Include clickable Markdown links to the sources you used.
"""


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


def _detect_class_and_nodes(text: str) -> tuple[str | None, str | None, list[str]]:
    tree = get_passive_tree()
    lower = text.lower()

    # Map common Turkish class words to PoE 2 English classes
    tr_class_map = {
        "okçu": "Ranger",
        "okcu": "Ranger",
        "büyücü": "Sorceress",
        "buyucu": "Sorceress",
        "cadı": "Witch",
        "cadi": "Witch",
        "savaşçı": "Warrior",
        "savasci": "Warrior",
        "keşiş": "Monk",
        "kesis": "Monk",
        "paralı asker": "Mercenary",
    }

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

    if not detected_class:
        for tr_word, eng_cls in tr_class_map.items():
            if tr_word in lower:
                detected_class = eng_cls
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


def _describe_agy_tool(tool_name: str, params: dict[str, Any]) -> str:
    if tool_name == "search_web":
        q = str(params.get("query") or "")
        return f"Web'de aranıyor: {q[:70]}..." if q else "Web'de canlı arama yapılıyor..."
    if tool_name == "read_url_content":
        url = str(params.get("url") or "")
        host = (urlparse(url).hostname or "").replace("www.", "")
        return f"Sayfa okunuyor ({host})..." if host else "Sayfa okunuyor..."
    if tool_name == "run_command":
        cmd = str(params.get("CommandLine") or params.get("command") or "")
        if "tree-path" in cmd:
            return "Pasif ağaç rotası ve puan maliyeti hesaplanıyor..."
        if "tree-search" in cmd or "tree-nearby" in cmd:
            return "PoE 2 Pasif Ağacı (v1.0) taranıyor..."
        if "wiki-page" in cmd or "wiki-search" in cmd:
            return "poe2wiki.net makalesi sorgulanıyor..."
        if "items" in cmd or "skills" in cmd:
            return "poe2wiki.net Cargo veritabanı sorgulanıyor..."
        return "PoE 2 veri aracı çalıştırılıyor..."
    return f"Araç çalışıyor: {tool_name}..."


def _extract_urls_from_text(text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    allowed = ("poe2wiki.net", "pathofexile.com", "mobalytics.gg", "poe2db.tw")
    for url in re.findall(r"https?://[^\s\)\]>\"']+", text):
        clean_url = url.rstrip(".,;)")
        host = (urlparse(clean_url).hostname or "").replace("www.", "").lower()
        if any(dom in host for dom in allowed):
            slug = clean_url.rstrip("/").split("/")[-1].replace("_", " ").replace("-", " ")
            title = slug[:50].title() if slug and not slug.startswith("http") else host
            found.append({"title": title, "url": clean_url, "domain": host})
    return found


def _build_agy_prompt(
    history: list[dict[str, str]],
    sources_mode: str,
    character_memory: dict[str, Any] | None = None,
    precomputed_blocks: list[str] | None = None,
) -> str:
    mobalytics_hint = (
        ", and especially `site:mobalytics.gg/poe-2/builds` since **+ Mobalytics** mode is ACTIVE (compare against Mobalytics meta builds!)"
        if sources_mode == "full"
        else " (do NOT search mobalytics.gg unless explicitly asked, since Wiki Only mode is active)"
    )
    sys_prompt = BASE_SYSTEM_PROMPT.format(
        python_exe=PYTHON_EXE,
        mobalytics_hint=mobalytics_hint,
    )

    conv_lines: list[str] = []
    for msg in history[-12:]:
        role = "USER" if msg["role"] == "user" else "ASSISTANT"
        conv_lines.append(f"[{role}]\n{msg['content']}")
    conversation_block = "\n\n".join(conv_lines)

    parts = [sys_prompt.strip()]
    mem_block = _format_character_memory(character_memory)
    if mem_block:
        parts.append(mem_block)

    if precomputed_blocks:
        parts.append("## PRECOMPUTED DETERMINISTIC DATA\n" + "\n\n".join(precomputed_blocks))

    parts.append(f"## CONVERSATION\n{conversation_block}")
    parts.append("Use your tools as needed, then give a clear, accurate, grounded response:")

    full_prompt = "\n\n---\n\n".join(parts)
    if len(full_prompt) > 27000:
        full_prompt = full_prompt[:27000]
    return full_prompt


async def stream_poe2_chat(
    history: list[dict[str, str]],
    mode: str = "auto",
    sources_mode: str = "wiki_only",
    session_id: str | None = None,
    attached_elements: list[dict[str, Any]] | None = None,
    loaded_build: dict[str, Any] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run Gemini 4 Neon via `agy` CLI with full multi-turn tool use + persistent session memory."""
    settings = get_settings()
    agy_path = shutil.which(settings.agy_bin)
    if not agy_path:
        yield {
            "type": "error",
            "message": f"`{settings.agy_bin}` CLI PATH içinde bulunamadı. Antigravity CLI kurup `agy login` yapmalısın.",
        }
        return

    if not history:
        yield {"type": "error", "message": "Mesaj geçmişi boş olamaz."}
        return

    latest_user_text = history[-1].get("content", "")
    model, route_reason = select_model(latest_user_text, mode, sources_mode=sources_mode)
    yield {"type": "meta", "model": model, "route_reason": route_reason}

    # Load existing session memory
    active_session = (
        session_store.get_session(session_id, include_messages=False)
        if session_id
        else None
    )
    char_mem = active_session["character_memory"] if active_session else None

    # Instant (<20ms) deterministic pre-compute for Ctrl+C items & mentioned class/nodes
    precomputed_blocks: list[str] = []
    sources: list[dict[str, str]] = []

    parsed_items: list[dict[str, Any]] = []
    if is_poe_item_text(latest_user_text):
        parsed_items = parse_poe2_items(latest_user_text)
        if parsed_items:
            yield {
                "type": "status",
                "tool": "item_parser",
                "label": f"{len(parsed_items)} item için kesin DPS & stat hesaplandı...",
            }
            precomputed_blocks.append(
                "### Deterministic PoE 2 Item Parser Output\n```json\n"
                + json.dumps(parsed_items, indent=2, ensure_ascii=False)
                + "\n```"
            )

    detected_cls, detected_asc, matched_nodes = _detect_class_and_nodes(latest_user_text)
    active_cls = detected_cls or ((char_mem or {}).get("class_name") or None)

    if matched_nodes and active_cls:
        tree = get_passive_tree()
        plan = tree.plan_path(start=active_cls, targets=matched_nodes)
        precomputed_blocks.append(
            "### Exact Passive Path Plan (v1.0)\n```json\n"
            + json.dumps(plan, indent=2, ensure_ascii=False)
            + "\n```"
        )
        sources.append(
            {
                "title": f"PoE 2 Passive Skill Tree (v{tree.version})",
                "url": "https://www.poe2wiki.net/wiki/Passive_skill",
                "domain": "poe2wiki.net",
            }
        )

    # Inject dragged-and-dropped Mobalytics items/skills/passives & active build context
    if attached_elements:
        precomputed_blocks.append(
            "### DRAGGED / SELECTED MOBALYTICS BUILD ELEMENTS THE USER IS ASKING ABOUT\n"
            "Explain specifically WHY each selected item/skill/node is in this build, "
            "what synergies it has with the build's skills/passives, and what budget or endgame alternatives exist.\n"
            "```json\n"
            + json.dumps(attached_elements, indent=2, ensure_ascii=False)[:4500]
            + "\n```"
        )

    if loaded_build:
        compact_build = {
            "title": loaded_build.get("title"),
            "url": loaded_build.get("url"),
            "tags": loaded_build.get("tags"),
            "variant": loaded_build.get("active_variant_title"),
            "items": [
                {
                    "slot": i.get("slot_label"),
                    "name": i.get("name"),
                    "rarity": i.get("rarity"),
                    "stats": i.get("stats"),
                    "modifiers": i.get("modifiers"),
                }
                for i in (loaded_build.get("items") or [])
            ],
            "skills": [
                {
                    "name": s.get("name"),
                    "supports": [sub.get("name") for sub in (s.get("supports") or [])],
                }
                for s in (loaded_build.get("skills") or [])
            ],
            "keystones": [k.get("name") for k in ((loaded_build.get("passives") or {}).get("keystones") or [])],
            "notables": [n.get("name") for n in ((loaded_build.get("passives") or {}).get("notables") or [])[:20]],
            "guide_notes": (loaded_build.get("guide_notes") or "")[:1500],
        }
        precomputed_blocks.append(
            "### LOADED MOBALYTICS BUILD CONTEXT\n```json\n"
            + json.dumps(compact_build, indent=2, ensure_ascii=False)[:6500]
            + "\n```"
        )
        if loaded_build.get("url"):
            sources.append(
                {
                    "title": loaded_build.get("title") or "Mobalytics Build",
                    "url": loaded_build["url"],
                    "domain": "mobalytics.gg",
                }
            )

    # Persist user message + auto-update session memory
    if session_id and active_session:
        session_store.append_message(session_id, "user", latest_user_text)
        updated_session = session_store.merge_auto_memory(
            session_id,
            class_name=detected_cls,
            ascendancy=detected_asc,
            passive_nodes=matched_nodes,
            parsed_items=parsed_items,
            user_text_for_title=latest_user_text,
        )
        if updated_session:
            char_mem = updated_session["character_memory"]
            yield {
                "type": "session_updated",
                "session": {
                    "id": updated_session["id"],
                    "title": updated_session["title"],
                    "env_key": updated_session["env_key"],
                    "env_title": updated_session["env_title"],
                    "has_build": updated_session["has_build"],
                    "character_memory": updated_session["character_memory"],
                    "updated_at": updated_session["updated_at"],
                },
            }

    yield {
        "type": "status",
        "tool": "agy",
        "label": "Neon araçları ve canlı kaynakları inceliyor...",
    }

    prompt = _build_agy_prompt(
        history,
        sources_mode=sources_mode,
        character_memory=char_mem,
        precomputed_blocks=precomputed_blocks,
    )

    cmd = [
        agy_path,
        "--model",
        model,
        "--mode",
        "auto",
        "--dangerously-skip-permissions",
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
        f"--print={prompt}",
    ]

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
            cwd=str(BACKEND_DIR),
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
                elif stype == "tool" and su.get("state") == "ACTIVE":
                    tname = str(su.get("tool_name") or "tool")
                    tinfo = su.get("tool_info") or {}
                    tparams = tinfo.get("parameters") if isinstance(tinfo, dict) else {}
                    yield {
                        "type": "status",
                        "tool": tname,
                        "label": _describe_agy_tool(tname, tparams or {}),
                    }
            elif ev_type == "result":
                res = ev.get("result") or {}
                if res.get("status") == "ERROR":
                    yield {
                        "type": "error",
                        "message": res.get("error") or "agy CLI hata döndürdü.",
                    }
                    return
                full_resp_text = res.get("response") or ""
                if not streamed_any_delta and full_resp_text:
                    collected_tokens.append(full_resp_text)
                    yield {"type": "token", "text": full_resp_text}
                sources.extend(_extract_urls_from_text(full_resp_text))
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
                "message": f"agy CLI çıkış kodu {proc.returncode}: {stderr_text[:400]}",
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
        yield {"type": "error", "message": "agy CLI isteği zaman aşımına uğradı."}
    except Exception as exc:
        if proc and proc.returncode is None:
            proc.kill()
        logger.exception("Error streaming from agy CLI")
        yield {"type": "error", "message": f"agy CLI hatası: {exc}"}
