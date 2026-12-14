# PoE 2 Oracle — Agent-Ready Setup Guide

> **Instructions for AI Coding Agents (Antigravity / Claude Code / OpenAI Codex / Cursor / Gemini CLI):**
> Read this file from top to bottom and execute every step in order for the user's operating system.
> - Do **NOT** configure `ANTHROPIC_API_KEY` or paid Anthropic API calls — `main` runs **100% locally via the `agy` CLI (`Gemini 4 Neon`)** plus free deterministic PoE 2 tools.
> - After setup, use the bundled PoE 2 Oracle skill (`.agents/skills/poe2-oracle/SKILL.md` / `.claude/skills/poe2-oracle/SKILL.md`) whenever working on PoE 2 data, passive tree queries, or build debugging.

---

## 1. Architecture Overview

- **LLM Engine (`backend/app/agent.py`):** Local **`agy` CLI** (`gemini-4-neon-low` / `medium` / `high`) invoked by FastAPI via `stream-json` with multi-turn tool use (`search_web`, `read_url_content`, and local `backend/scripts/poe2_tool.py`).
- **Deterministic PoE 2 Engines (100% Free, Local):**
  - `backend/data/tree.json`: Full PoE 2 v1.0 Passive Skill Tree (5,422 nodes, x/y coordinates, BFS shortest-path & stat aggregation).
  - `backend/app/item_parser.py`: Deterministic PoE 2 `Ctrl+C` item DPS & resistance calculator.
  - `backend/app/pob_parser.py`: Path of Building 2 (PoB2) importer (share code, `pobb.in`, and 1-click local PoB2 XML refresh) with automatic `poe2wiki.net` artwork enrichment.
  - `backend/app/tools/wiki.py`: Official `poe2wiki.net` MediaWiki + Cargo JSON API (12h cache).
  - `backend/app/sessions.py`: Local SQLite database (`backend/data/sessions.db`, gitignored) storing isolated **Build Environments**, chat sessions, and pinned character memory.
- **Visual Mobalytics Build Inspector (`backend/app/mobalytics_parser.py`):**
  - Optional: extracts `.avif` item artwork, skill/support links, and passive nodes from any `https://mobalytics.gg/poe-2/builds/...` URL via Firecrawl v2 (free tier available at `firecrawl.dev`).
- **Single-Server Desktop App:** Next.js frontend is exported statically to `frontend/out` and served directly by FastAPI on `http://127.0.0.1:8765`.

---

## 2. Prerequisites Check

Verify all 3 runtimes are installed and authenticated before proceeding:

```bash
python --version    # Requires Python 3.11+ (use python3 on macOS/Linux)
node --version      # Requires Node.js 20+
agy --version       # Requires Antigravity CLI (agy)
agy models          # Must list gemini-4-neon-low / medium / high (if not logged in, ask the user to run `agy login`)
```

---

## 3. Backend Setup (Python + FastAPI + Tools)

### Windows (PowerShell)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### macOS / Linux (Bash/Zsh)
```bash
cd backend
python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

### Configure `backend/.env`
Ensure `backend/.env` contains:
```env
AGY_BIN=agy
AGY_FAST_MODEL=gemini-4-neon-low
AGY_AUTO_MODEL=gemini-4-neon-medium
AGY_DEEP_MODEL=gemini-4-neon-high
AGY_TIMEOUT_SECONDS=120

# Optional: Required ONLY to visually extract items/images from Mobalytics build URLs (free tier at firecrawl.dev)
FIRECRAWL_API_KEY=

# Optional
TAVILY_API_KEY=
REDIS_URL=
CACHE_TTL_SECONDS=43200
MAX_PAGE_CHARS=12000
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:8765
```
*(If the user provides a `FIRECRAWL_API_KEY`, write it into `backend/.env`. Do NOT ask for an `ANTHROPIC_API_KEY`.)*

### Refresh PoE 2 Passive Skill Tree (Optional — `tree.json` is already bundled)
To update `backend/data/tree.json` for a newer PoE 2 patch:
```bash
# Windows
.\.venv\Scripts\python.exe scripts\update_tree.py 1_0
# macOS / Linux
./.venv/bin/python scripts/update_tree.py 1_0
```

### Verify Backend Tests
```bash
# Windows
.\.venv\Scripts\pytest.exe -v
# macOS / Linux
./.venv/bin/pytest -v
```
Expected: All tests pass (`test_item_parser.py`, `test_passive_tree.py`, `test_pob_parser.py`, `test_sessions.py`).

---

## 4. Frontend Build (Static Export for Single-Server App)

From the repo root:

### Windows (PowerShell)
```powershell
cd frontend
npm install
$env:NEXT_PUBLIC_API_URL=""
npm run build
```

### macOS / Linux
```bash
cd frontend
npm install
NEXT_PUBLIC_API_URL="" npm run build
```

Expected: Static files exported cleanly into `frontend/out/`.

---

## 5. Launch the App

### Windows — Silent Desktop App + Shortcuts (Zero Terminal Window)
Run from the repo root to create Desktop and Start Menu shortcuts:
```powershell
$RepoRoot = (Get-Location).Path
$WshShell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")) {
    $lnk = $WshShell.CreateShortcut((Join-Path $dir 'PoE 2 Oracle.lnk'))
    $lnk.TargetPath = 'wscript.exe'
    $lnk.Arguments = "`"$RepoRoot\launch_app.vbs`""
    $lnk.WorkingDirectory = $RepoRoot
    $lnk.IconLocation = "$RepoRoot\assets\poe2-oracle.ico,0"
    $lnk.Description = 'PoE 2 Build & Mechanics Oracle'
    $lnk.Save()
}
```
Launch immediately:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\launch_app.ps1
```
Stop background server:
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\stop_app.ps1
```

### macOS / Linux
```bash
cd backend
./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765
```
Then open `http://127.0.0.1:8765` in your browser.

---

## 6. Final Verification Checklist

Verify the health and passive tree endpoints after launching:
```bash
curl -s http://127.0.0.1:8765/api/health
curl -s http://127.0.0.1:8765/api/passive-tree/layout | head -c 300
```
*(On Windows PowerShell, use `Invoke-WebRequest -Uri http://127.0.0.1:8765/api/health -UseBasicParsing`.)*

- `backend_engine` must be `"agy-cli"` and `agy_cli_found` must be `true`.
- `passive_tree.nodes` must be `> 4000`.

---

## 7. Multi-Agent Skills & Conventions

This repo ships with agent instructions and skills automatically discovered by modern coding agents:
- **Antigravity / OpenAI Codex / Cursor / Gemini CLI:** Reads `AGENTS.md` and `.agents/skills/poe2-oracle/SKILL.md`.
- **Claude Code:** Reads `CLAUDE.md` and `.claude/skills/poe2-oracle/SKILL.md`.

All coding agents working in this repo can invoke `backend/scripts/poe2_tool.py` directly for deterministic PoE 2 passive tree pathing, wiki/Cargo lookups, and build verification.
