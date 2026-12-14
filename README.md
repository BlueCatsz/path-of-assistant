# PoE 2 Build & Mechanics Oracle (Hybrid Workspace)

An open-source, local-first **Path of Exile 2** build strategist, visual character workspace, and mechanics advisor. Runs as a single-server desktop app (FastAPI + Next.js static export) with **zero paid LLM API keys required** (powered locally via Antigravity `agy` CLI + Gemini 4 Neon, plus deterministic PoE 2 engines).

> **Looking for the legacy Claude API + Docker web deployment?** Check out the [`api-web`](../../tree/api-web) branch.

---

## Features

- **Visual Build Workspace (Collapsible, Chat-First):**
  - **Equipment Paperdoll:** Full PoE 2 gear grid with real `poe2wiki.net` / `.avif` item artwork.
  - **3-Column Skills & Support Gems Grid:** Drag-and-drop any skill, support gem, item, or passive node straight into chat to ask about synergies or upgrades.
  - **Interactive Passive Tree Canvas:** Full PoE 2 v1.0 Passive Skill Tree (5,422 nodes) with pan/zoom and highlighted allocated nodes.
- **Path of Building 2 (PoB2) Full Character Import:**
  - Import from a PoB2 share code, `pobb.in` link, or **1-click local PoB2 XML refresh** directly from your PC.
  - Automatically enriches items, skills, and support gems with real `poe2wiki.net` artwork and syncs your character into Build Memory.
- **Visual Mobalytics Build Inspector:**
  - Paste any `mobalytics.gg/poe-2/builds/...` URL to extract items, skills, passives, and guide notes (optional `FIRECRAWL_API_KEY`).
- **Build Environments & Persistent Memory (SQLite):**
  - Organize separate builds/characters into isolated environments with persistent chat history and pinned Build Memory (`backend/data/sessions.db`).
- **Deterministic Local PoE 2 Tools (`backend/scripts/poe2_tool.py`):**
  - **Passive Tree Graph Engine:** Exact BFS shortest-path point cost and summed route stats across all 5,422 nodes.
  - **`Ctrl+C` Item DPS & Resistance Parser:** Deterministic pDPS, eDPS, Total DPS, Crit, and Resistance calculations before the LLM analyzes your gear.
  - **`poe2wiki.net` MediaWiki + Cargo API:** Live structured item & skill database queries with 12-hour caching.
- **Multi-Agent Ready (Antigravity, Claude Code, Codex, Cursor, Gemini CLI):**
  - Includes [`SETUP.md`](SETUP.md), [`AGENTS.md`](AGENTS.md), [`CLAUDE.md`](CLAUDE.md), and cross-agent skills in [`.agents/skills/poe2-oracle/SKILL.md`](.agents/skills/poe2-oracle/SKILL.md) and [`.claude/skills/poe2-oracle/SKILL.md`](.claude/skills/poe2-oracle/SKILL.md).

---

## Quick Setup (Let Your AI Coding Agent Do It)

Open this repository in **Antigravity**, **Claude Code**, **OpenAI Codex**, **Cursor**, or **Gemini CLI** and tell it:

> *"Read `SETUP.md` and set up the entire project for me."*

Or follow [`SETUP.md`](SETUP.md) manually (takes ~2 minutes on Windows, macOS, or Linux).

---

## Project Structure

```text
poe2-rag/
├── backend/
│   ├── app/
│   │   ├── agent.py              # agy CLI streaming agent + tool orchestration
│   │   ├── main.py               # FastAPI server + static frontend host
│   │   ├── passive_tree.py       # PoE 2 v1.0 Passive Tree BFS & stat engine
│   │   ├── item_parser.py        # Deterministic Ctrl+C PoE 2 item DPS parser
│   │   ├── pob_parser.py         # Path of Building 2 (code / pobb.in / local XML)
│   │   ├── mobalytics_parser.py  # Visual Mobalytics build extractor
│   │   ├── sessions.py           # SQLite Build Environments & chat history
│   │   └── tools/                # poe2wiki.net MediaWiki + Cargo API tools
│   ├── data/tree.json            # PoE 2 v1.0 Passive Skill Tree (5,422 nodes)
│   ├── scripts/
│   │   ├── poe2_tool.py          # CLI wrapper for all deterministic PoE 2 tools
│   │   └── update_tree.py        # Refresh tree.json for future PoE 2 patches
│   └── tests/                    # Pytest test suite
├── frontend/                     # Next.js + Tailwind visual workspace & chat UI
├── .agents/skills/poe2-oracle/   # Cross-agent skill (Antigravity / Codex / Cursor)
├── .claude/skills/poe2-oracle/   # Claude Code skill mirror
├── AGENTS.md                     # Universal agent instructions
├── CLAUDE.md                     # Claude Code instructions
├── SETUP.md                      # Step-by-step agent & human setup guide
├── launch_app.ps1 / .vbs         # Silent Windows desktop app launcher
└── stop_app.ps1                  # Stop background server
```

## Branches

- **`main`** — Hybrid Workspace (Desktop app, PoB2 import, Mobalytics Inspector, Passive Tree Canvas, Equipment Paperdoll, local `agy` CLI engine).
- **`api-web`** — Original Claude API (`ANTHROPIC_API_KEY`) + Docker Compose web deployment.
