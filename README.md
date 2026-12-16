# Path of Assistant (PoE 2 Assistant)

**Website:** [pathofassistant.ariftahab.dev](https://pathofassistant.ariftahab.dev/)

**Path of Assistant** is an open-source, local-first **Path of Exile 2 (PoE 2)** build guide workspace, Path of Building 2 (PoB2) companion, and AI mechanics advisor. Runs as a single-server desktop app (FastAPI + Next.js static export) with **zero paid LLM API keys required** — powered by your chosen local CLI (`agy`, `gemini`, `codex`, `claude`, `opencode`, `cursor`, `copilot`, `qwen`, `amp`, or `goose`) plus deterministic PoE 2 engines.

[![Watch the 1-Minute Path of Assistant Live Demo](assets/demo-thumbnail.jpg)](https://www.youtube.com/watch?v=Gkoc9WLpJpE)

> **▶ [Watch the 1-minute live demo on YouTube](https://www.youtube.com/watch?v=Gkoc9WLpJpE)** (or on [pathofassistant.ariftahab.dev](https://pathofassistant.ariftahab.dev/#workspace)) — 1-click PoB2 import, live Act resistance analysis, support gem optimization, Passive Skill Tree routing, and `Ctrl+C` item DPS comparison.

---

## Features

- **Visual Build Workspace (Collapsible, Chat-First):**
  - **Equipment Paperdoll:** Full PoE 2 gear grid with real `poe2wiki.net` / `.avif` item artwork.
  - **3-Column Skills & Support Gems Grid:** Drag-and-drop any skill, support gem, item, or passive node straight into chat to ask about synergies or upgrades.
  - **Interactive Passive Tree Canvas:** Full PoE 2 v1.0 Passive Skill Tree (5,422 nodes) with pan/zoom and highlighted allocated nodes.
- **Path of Building 2 (PoB2) Full Character Import:**
  - Import from a PoB2 share code, `pobb.in` link, or **1-click local PoB2 XML refresh** directly from your PC.
  - Reads PoB2's authoritative datamined `<PlayerStat>` and `<Config>` values directly (DPS, Life, ES, Spirit, EHP, and resistances **including your active PoB2 Configuration Act penalty & overcap**) — displayed in a live character stats bar and injected into the AI context so the assistant never manually re-sums or guesses your numbers.
  - Automatically enriches items, skills, and support gems with real `poe2wiki.net` artwork and syncs your character into Build Memory.
- **Visual Mobalytics Build Inspector:**
  - Paste any `mobalytics.gg/poe-2/builds/...` URL to extract items, skills, passives, and guide notes.
- **Build Environments & Persistent Memory (SQLite):**
  - Organize separate builds/characters into isolated environments with persistent chat history, stateful `agy` CLI conversation resume, smart context budgeting, and pinned Build Memory (`backend/data/sessions.db`).
- **Deterministic Local PoE 2 Tools (`backend/scripts/poe2_tool.py`):**
  - **Passive Tree Graph Engine:** Exact BFS shortest-path point cost and summed route stats across all 5,422 nodes.
  - **`Ctrl+C` Item DPS & Resistance Parser:** Deterministic pDPS, eDPS, Total DPS, Crit, and Resistance calculations before the LLM analyzes your gear.
  - **`poe2wiki.net` MediaWiki + Cargo API:** Live structured item & skill database queries with 12-hour caching.
- **Pluggable Local CLI Runtime (`CLI_PROVIDER` — 10 CLIs supported):**
  - Choose your local CLI during setup: **Antigravity (`agy`)** *(recommended default)*, **Google Gemini CLI (`gemini`)**, **OpenAI Codex CLI (`codex`)**, **OpenCode CLI (`opencode`)**, **Cursor Agent CLI (`cursor`)**, **GitHub Copilot CLI (`copilot`)**, **Qwen Code CLI (`qwen`)**, **Sourcegraph Amp CLI (`amp`)**, **Block Goose CLI (`goose`)**, or **Claude Code CLI (`claude`)** *(⚠️ note: Anthropic's Consumer ToS prohibits routing Pro/Max OAuth subscriptions through third-party apps; use `claude` CLI at your own risk or with API auth)*.
- **MCP Server Mode (`backend/mcp_server.py` — [`mcp-setup.md`](mcp-setup.md)):**
  - Can also be installed as a standalone `stdio` MCP server for Antigravity, Claude Desktop, Claude Code, Cursor, Codex, or Gemini CLI (exposes all 12 deterministic PoE 2 tools; visual web UI panels like Passive Tree Canvas, Paperdoll, and Drag-to-Chat are only available in the full Hybrid Workspace).
  - Browse tools, inspect quality score, or test online via [Glama MCP Server Listing](https://glama.ai/mcp/servers/ariftahab/path-of-assistant):

  [![Path of Assistant MCP server](https://glama.ai/mcp/servers/ariftahab/path-of-assistant/badges/score.svg)](https://glama.ai/mcp/servers/ariftahab/path-of-assistant)
- **Multi-Agent Ready for Setup & Development (Antigravity, Claude Code, Codex, Cursor, Gemini CLI, OpenCode):**
  - Includes [`SETUP.md`](SETUP.md) (your agent asks whether you want the Full Hybrid Workspace, MCP Server only, or both, and which local CLI to use), [`mcp-setup.md`](mcp-setup.md), [`AGENTS.md`](AGENTS.md), [`CLAUDE.md`](CLAUDE.md), and cross-agent skills in [`.agents/skills/poe2-oracle/SKILL.md`](.agents/skills/poe2-oracle/SKILL.md) and [`.claude/skills/poe2-oracle/SKILL.md`](.claude/skills/poe2-oracle/SKILL.md).

---

## Quick Setup (Let Your AI Coding Agent Do It)

Open this repository in **Antigravity**, **Claude Code**, **OpenAI Codex**, **Cursor**, **Gemini CLI**, or **OpenCode** and tell it:

> *"Read `SETUP.md` and set up the entire project for me."*

Or follow [`SETUP.md`](SETUP.md) manually (takes ~2 minutes on Windows, macOS, or Linux).

---

## Project Structure

```text
path-of-assistant/
├── backend/
│   ├── app/
│   │   ├── agent.py              # Local CLI streaming agent (agy/gemini/codex/claude/opencode) + tool orchestration
│   │   ├── main.py               # FastAPI server + static frontend host
│   │   ├── passive_tree.py       # PoE 2 v1.0 Passive Tree BFS & stat engine
│   │   ├── item_parser.py        # Deterministic Ctrl+C PoE 2 item DPS parser
│   │   ├── pob_parser.py         # Path of Building 2 (code / pobb.in / local XML + PlayerStat & Config)
│   │   ├── mobalytics_parser.py  # Visual Mobalytics build extractor
│   │   ├── sessions.py           # SQLite Build Environments & chat history
│   │   └── tools/                # poe2wiki.net MediaWiki + Cargo API tools
│   ├── data/tree.json            # PoE 2 v1.0 Passive Skill Tree (5,422 nodes)
│   ├── mcp_server.py             # Standalone MCP stdio server (12 PoE 2 tools)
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
├── mcp-setup.md                  # MCP Server setup guide & feature comparison
├── launch_app.ps1 / .vbs         # Silent Windows desktop app launcher
└── stop_app.ps1                  # Stop background server
```

---

## Credits & Acknowledgements

- **[Path of Building Community (PoE 2)](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2):** Passive Skill Tree data (`tree.json` via `scripts/update_tree.py`) and Path of Building 2 XML / share-code build import & local sync support.
- **[PoE 2 Wiki (poe2wiki.net)](https://www.poe2wiki.net):** Community-maintained MediaWiki & Cargo API for structured item/skill data and real in-game item & gem artwork.
- **[pobb.in](https://pobb.in) & [Mobalytics](https://mobalytics.gg/poe-2):** Supported build link sources for importing builds into the visual workspace.
- **Disclaimer:** This is an independent, fan-made open-source project and is not affiliated with, endorsed, or sponsored by **Grinding Gear Games**. Path of Exile 2 is a trademark of Grinding Gear Games.

## License

This project is licensed under the [MIT License](LICENSE).
