from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sys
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


def _resolve_python_exe() -> str:
    win_py = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
    if win_py.exists():
        return str(win_py)
    unix_py = BACKEND_DIR / ".venv" / "bin" / "python"
    if unix_py.exists():
        return str(unix_py)
    return sys.executable


PYTHON_EXE = _resolve_python_exe()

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


def _format_character_memory(mem: dict[str, Any] | None, max_chars: int = 4000) -> str:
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

    lines: list[str] = ["## PINNED CHARACTER & BUILD MEMORY (ALWAYS REMEMBER THIS CHARACTER)"]
    identity_parts = [
        p
        for p in [
            mem.get("class_name"),
            mem.get("ascendancy"),
            mem.get("level_or_stage"),
        ]
        if p
    ]
    if identity_parts:
        lines.append("- **Character:** " + " / ".join(str(p) for p in identity_parts))

    skills = mem.get("main_skills") or []
    if skills:
        lines.append("- **Main Skills:** " + ", ".join(str(s) for s in skills[:12]))

    passives = mem.get("passive_nodes") or []
    if passives:
        lines.append("- **Notable/Keystone Passives:** " + ", ".join(str(n) for n in passives[:25]))

    items = mem.get("equipped_items") or []
    if items:
        lines.append("- **Equipped Items:**")
        for it in items[:15]:
            if isinstance(it, dict):
                name = it.get("name") or it.get("base_type") or "Item"
                rarity = it.get("rarity") or ""
                dps = it.get("dps")
                dps_str = (
                    f" [DPS: {dps.get('total_dps')}]"
                    if isinstance(dps, dict) and dps.get("total_dps")
                    else ""
                )
                mods = [str(m) for m in (it.get("mods") or [])[:5]]
                mods_str = (" — " + "; ".join(mods)) if mods else ""
                lines.append(f"  - {name} ({rarity}){dps_str}{mods_str}")
            else:
                lines.append(f"  - {it}")

    notes = str(mem.get("notes") or "").strip()
    if notes:
        lines.append(f"- **Notes:** {notes[:800]}")

    block = "\n".join(lines)
    if len(block) > max_chars:
        block = block[: max_chars - 20].rstrip() + "\n... [memory trimmed]"
    return block


def _format_compact_build(loaded_build: dict[str, Any] | None, max_chars: int = 5500) -> str:
    if not loaded_build:
        return ""

    lines: list[str] = ["## LOADED BUILD CONTEXT"]
    title = loaded_build.get("title") or "Loaded Build"
    variant = loaded_build.get("active_variant_title") or ""
    url = loaded_build.get("url") or ""
    tags = loaded_build.get("tags") or []

    header = f"**{title}**" + (f" ({variant})" if variant else "")
    lines.append(header)
    if url:
        lines.append(f"- **Source:** {url}")
    if tags:
        lines.append("- **Tags:** " + ", ".join(str(t) for t in tags[:10]))

    items = loaded_build.get("items") or []
    if items:
        lines.append("\n### Gear")
        for item in items[:18]:
            slot = item.get("slot_label") or item.get("slot") or "Slot"
            name = item.get("name") or "Unknown"
            rarity = item.get("rarity") or ""
            details: list[str] = []
            for st in (item.get("stats") or [])[:3]:
                details.append(str(st))
            for mod in (item.get("modifiers") or [])[:5]:
                details.append(str(mod))
            detail_str = (" | " + "; ".join(details)) if details else ""
            lines.append(f"- **{slot}**: {name}" + (f" ({rarity})" if rarity else "") + detail_str)

    skills = loaded_build.get("skills") or []
    if skills:
        lines.append("\n### Skills & Supports")
        for sk in skills[:14]:
            sk_name = sk.get("name") or "Skill"
            supports = [str(sub.get("name")) for sub in (sk.get("supports") or []) if sub.get("name")]
            if supports:
                lines.append(f"- **{sk_name}**: {', '.join(supports)}")
            else:
                lines.append(f"- **{sk_name}**")

    passives = loaded_build.get("passives") or {}
    keystones = [str(k.get("name")) for k in (passives.get("keystones") or []) if k.get("name")]
    notables = [str(n.get("name")) for n in (passives.get("notables") or [])[:25] if n.get("name")]
    if keystones:
        lines.append("\n- **Keystones:** " + ", ".join(keystones))
    if notables:
        lines.append("- **Notables:** " + ", ".join(notables))

    guide_notes = str(loaded_build.get("guide_notes") or "").strip()
    if guide_notes:
        lines.append(f"\n### Guide Notes\n{guide_notes[:1200]}")

    block = "\n".join(lines)
    if len(block) > max_chars:
        block = block[: max_chars - 20].rstrip() + "\n... [build trimmed]"
    return block


def _compute_context_hash(
    character_memory: dict[str, Any] | None,
    loaded_build: dict[str, Any] | None,
    sources_mode: str,
) -> str:
    payload = {
        "sources_mode": sources_mode,
        "memory": _format_character_memory(character_memory),
        "build": _format_compact_build(loaded_build),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _format_recent_history(
    history: list[dict[str, str]],
    max_prior_turns: int = 6,
    max_turn_chars: int = 1200,
    max_total_chars: int = 6000,
) -> str:
    """Format prior conversation turns (excluding the latest user message) within a strict budget."""
    prior = history[:-1]
    if not prior:
        return ""

    selected: list[str] = []
    used_chars = 0
    for msg in reversed(prior[-max_prior_turns:]):
        role = "USER" if msg.get("role") == "user" else "ASSISTANT"
        content = str(msg.get("content") or "").strip()
        if len(content) > max_turn_chars:
            content = content[: max_turn_chars - 16].rstrip() + " ... [trimmed]"
        entry = f"[{role}]\n{content}"
        if used_chars + len(entry) > max_total_chars and selected:
            break
        selected.append(entry)
        used_chars += len(entry)

    selected.reverse()
    return "\n\n".join(selected)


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


def _build_system_prompt(sources_mode: str) -> str:
    mobalytics_hint = (
        ", and especially `site:mobalytics.gg/poe-2/builds` since **+ Mobalytics** mode is ACTIVE (compare against Mobalytics meta builds!)"
        if sources_mode == "full"
        else " (do NOT search mobalytics.gg unless explicitly asked, since Wiki Only mode is active)"
    )
    return BASE_SYSTEM_PROMPT.format(
        python_exe=PYTHON_EXE,
        mobalytics_hint=mobalytics_hint,
    ).strip()


def _build_fresh_prompt(
    history: list[dict[str, str]],
    sources_mode: str,
    character_memory: dict[str, Any] | None = None,
    loaded_build: dict[str, Any] | None = None,
    precomputed_blocks: list[str] | None = None,
) -> str:
    """Build a full initial/fallback prompt with priority budgeting. Never truncates system prompt or latest user message."""
    latest_user_text = str(history[-1].get("content") or "")
    parts: list[str] = [_build_system_prompt(sources_mode)]

    mem_block = _format_character_memory(character_memory)
    if mem_block:
        parts.append(mem_block)

    build_block = _format_compact_build(loaded_build)
    if build_block:
        parts.append(build_block)

    prior_history = _format_recent_history(history)
    if prior_history:
        parts.append(f"## PRIOR CONVERSATION SUMMARY\n{prior_history}")

    if precomputed_blocks:
        parts.append("## PRECOMPUTED DETERMINISTIC DATA\n" + "\n\n".join(precomputed_blocks))

    parts.append(f"## LATEST USER MESSAGE\n{latest_user_text}")
    parts.append("Use your tools as needed, then give a clear, accurate, grounded response:")

    return "\n\n---\n\n".join(parts)


def _build_resumed_prompt(
    latest_user_text: str,
    *,
    context_changed: bool,
    character_memory: dict[str, Any] | None = None,
    loaded_build: dict[str, Any] | None = None,
    precomputed_blocks: list[str] | None = None,
) -> str:
    """Build a lightweight follow-up prompt for an active `agy --conversation` session."""
    parts: list[str] = []

    if context_changed:
        delta_sections: list[str] = []
        mem_block = _format_character_memory(character_memory)
        if mem_block:
            delta_sections.append(mem_block)
        build_block = _format_compact_build(loaded_build)
        if build_block:
            delta_sections.append(build_block)
        if delta_sections:
            parts.append(
                "## UPDATED BUILD / CHARACTER CONTEXT (Supersedes earlier build data)\n\n"
                + "\n\n".join(delta_sections)
            )

    if precomputed_blocks:
        parts.append("## PRECOMPUTED DETERMINISTIC DATA\n" + "\n\n".join(precomputed_blocks))

    parts.append(latest_user_text)
    return "\n\n---\n\n".join(parts)


async def _run_agy_turn(
    agy_path: str,
    model: str,
    prompt: str,
    timeout_seconds: int,
    conversation_id: str | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Execute one turn via `agy --input-format stream-json --output-format stream-json` over stdin."""
    cmd = [
        agy_path,
        "--model",
        model,
        "--mode",
        "auto",
        "--dangerously-skip-permissions",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
    ]
    if conversation_id:
        cmd.extend(["--conversation", conversation_id])

    proc: asyncio.subprocess.Process | None = None
    captured_conv_id = conversation_id or ""
    streamed_any_delta = False

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(BACKEND_DIR),
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

        assert proc.stdin is not None
        assert proc.stdout is not None

        ndjson_msg = (
            json.dumps(
                {"event": "user", "message": {"content": prompt}},
                ensure_ascii=False,
            )
            + "\n"
        )
        proc.stdin.write(ndjson_msg.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()

        while True:
            raw_line = await asyncio.wait_for(
                proc.stdout.readline(), timeout=timeout_seconds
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
            if ev_type == "init":
                cid = str(ev.get("conversation_id") or "").strip()
                if cid:
                    captured_conv_id = cid
            elif ev_type == "step_update":
                su = ev.get("step_update") or {}
                stype = su.get("step_type")
                if stype == "agent_response":
                    delta = su.get("text_delta") or ""
                    if delta:
                        streamed_any_delta = True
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
                cid = str(res.get("conversation_id") or "").strip()
                if cid:
                    captured_conv_id = cid
                if res.get("status") == "ERROR":
                    yield {
                        "type": "_turn_error",
                        "message": res.get("error") or "agy CLI hata döndürdü.",
                        "streamed_any_delta": streamed_any_delta,
                    }
                    return
                yield {
                    "type": "_turn_result",
                    "conversation_id": captured_conv_id,
                    "response": res.get("response") or "",
                    "usage": res.get("usage") or {},
                    "streamed_any_delta": streamed_any_delta,
                }
                break

        await proc.wait()
        if proc.returncode and proc.returncode != 0 and not streamed_any_delta:
            stderr_text = (
                (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
                if proc.stderr
                else ""
            )
            yield {
                "type": "_turn_error",
                "message": f"agy CLI çıkış kodu {proc.returncode}: {stderr_text[:400]}",
                "streamed_any_delta": streamed_any_delta,
            }

    except asyncio.TimeoutError:
        if proc and proc.returncode is None:
            proc.kill()
        yield {
            "type": "_turn_error",
            "message": "agy CLI isteği zaman aşımına uğradı.",
            "streamed_any_delta": streamed_any_delta,
        }
    except Exception as exc:
        if proc and proc.returncode is None:
            proc.kill()
        logger.exception("Error streaming from agy CLI")
        yield {
            "type": "_turn_error",
            "message": f"agy CLI hatası: {exc}",
            "streamed_any_delta": streamed_any_delta,
        }


async def stream_poe2_chat(
    history: list[dict[str, str]],
    mode: str = "auto",
    sources_mode: str = "wiki_only",
    session_id: str | None = None,
    attached_elements: list[dict[str, Any]] | None = None,
    loaded_build: dict[str, Any] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Run Gemini 4 Neon via `agy` CLI over stdin (`stream-json`) with stateful `--conversation` resume + smart context budgeting."""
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

    # Load existing session memory & agy conversation state
    active_session = (
        session_store.get_session(session_id, include_messages=False)
        if session_id
        else None
    )
    char_mem = active_session["character_memory"] if active_session else None
    existing_conv_id = (
        str(active_session.get("agy_conversation_id") or "").strip()
        if active_session
        else ""
    )
    existing_ctx_hash = (
        str(active_session.get("agy_context_hash") or "").strip()
        if active_session
        else ""
    )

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

    # Inject dragged-and-dropped items/skills/passives (always kept intact)
    if attached_elements:
        precomputed_blocks.append(
            "### DRAGGED / SELECTED BUILD ELEMENTS THE USER IS ASKING ABOUT\n"
            "Explain specifically WHY each selected item/skill/node is in this build, "
            "what synergies it has with the build's skills/passives, and what budget or endgame alternatives exist.\n"
            "```json\n"
            + json.dumps(attached_elements, indent=2, ensure_ascii=False)[:4500]
            + "\n```"
        )

    if loaded_build and loaded_build.get("url"):
        sources.append(
            {
                "title": loaded_build.get("title") or "Loaded Build",
                "url": loaded_build["url"],
                "domain": (urlparse(loaded_build["url"]).hostname or "mobalytics.gg").replace("www.", ""),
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

    current_ctx_hash = _compute_context_hash(char_mem, loaded_build, sources_mode)
    use_resume = bool(existing_conv_id)

    if use_resume:
        prompt = _build_resumed_prompt(
            latest_user_text,
            context_changed=(existing_ctx_hash != current_ctx_hash),
            character_memory=char_mem,
            loaded_build=loaded_build,
            precomputed_blocks=precomputed_blocks,
        )
    else:
        prompt = _build_fresh_prompt(
            history,
            sources_mode=sources_mode,
            character_memory=char_mem,
            loaded_build=loaded_build,
            precomputed_blocks=precomputed_blocks,
        )

    usage_out = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    collected_tokens: list[str] = []
    captured_conv_id = existing_conv_id
    turn_succeeded = False
    retry_fresh = False

    async for ev in _run_agy_turn(
        agy_path=agy_path,
        model=model,
        prompt=prompt,
        timeout_seconds=settings.agy_timeout_seconds,
        conversation_id=existing_conv_id if use_resume else None,
    ):
        etype = ev.get("type")
        if etype == "token":
            collected_tokens.append(ev["text"])
            yield ev
        elif etype == "status":
            yield ev
        elif etype == "_turn_result":
            turn_succeeded = True
            captured_conv_id = ev.get("conversation_id") or captured_conv_id
            full_resp_text = ev.get("response") or ""
            if not ev.get("streamed_any_delta") and full_resp_text:
                collected_tokens.append(full_resp_text)
                yield {"type": "token", "text": full_resp_text}
            sources.extend(_extract_urls_from_text(full_resp_text))
            u = ev.get("usage") or {}
            usage_out["input_tokens"] = u.get("input_tokens", 0) or 0
            usage_out["output_tokens"] = u.get("output_tokens", 0) or 0
            usage_out["cache_read_input_tokens"] = u.get("cache_read_tokens", 0) or 0
        elif etype == "_turn_error":
            if use_resume and not ev.get("streamed_any_delta"):
                logger.warning(
                    "Resuming agy conversation %s failed (%s); falling back to a fresh session.",
                    existing_conv_id,
                    ev.get("message"),
                )
                if session_id and active_session:
                    session_store.clear_agy_state(session_id)
                retry_fresh = True
                break
            yield {"type": "error", "message": ev.get("message") or "agy CLI hatası."}
            return

    if retry_fresh:
        fresh_prompt = _build_fresh_prompt(
            history,
            sources_mode=sources_mode,
            character_memory=char_mem,
            loaded_build=loaded_build,
            precomputed_blocks=precomputed_blocks,
        )
        async for ev in _run_agy_turn(
            agy_path=agy_path,
            model=model,
            prompt=fresh_prompt,
            timeout_seconds=settings.agy_timeout_seconds,
            conversation_id=None,
        ):
            etype = ev.get("type")
            if etype == "token":
                collected_tokens.append(ev["text"])
                yield ev
            elif etype == "status":
                yield ev
            elif etype == "_turn_result":
                turn_succeeded = True
                captured_conv_id = ev.get("conversation_id") or ""
                full_resp_text = ev.get("response") or ""
                if not ev.get("streamed_any_delta") and full_resp_text:
                    collected_tokens.append(full_resp_text)
                    yield {"type": "token", "text": full_resp_text}
                sources.extend(_extract_urls_from_text(full_resp_text))
                u = ev.get("usage") or {}
                usage_out["input_tokens"] = u.get("input_tokens", 0) or 0
                usage_out["output_tokens"] = u.get("output_tokens", 0) or 0
                usage_out["cache_read_input_tokens"] = u.get("cache_read_tokens", 0) or 0
            elif etype == "_turn_error":
                yield {"type": "error", "message": ev.get("message") or "agy CLI hatası."}
                return

    if turn_succeeded and session_id and active_session and captured_conv_id:
        session_store.set_agy_state(session_id, captured_conv_id, current_ctx_hash)

    sources = _dedupe_sources(sources)
    final_answer = "".join(collected_tokens).strip()
    if session_id and active_session and final_answer:
        session_store.append_message(session_id, "assistant", final_answer, sources=sources)

    if sources:
        yield {"type": "citations", "sources": sources}
    yield {"type": "done", "usage": usage_out}
