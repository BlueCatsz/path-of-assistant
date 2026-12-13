# PoE 2 Oracle — Agent-Ready Setup Guide (`agy` CLI + Gemini 4 Neon)

> **Instructions for AI Agents (Claude Code / Antigravity / Neon):**
> Read this file from top to bottom and execute every step in order. Do **NOT** configure `ANTHROPIC_API_KEY` or paid Anthropic API calls — this branch runs **100% through the local `agy` CLI (`Gemini 4 Neon`)**.

---

## 1. Architecture Overview (What You Are Installing)

- **LLM Engine:** Local **`agy` CLI** (`gemini-4-neon-low` / `medium` / `high`) invoked by FastAPI via `stream-json` with full multi-turn tool use (`search_web`, `read_url_content`, and local `backend/scripts/poe2_tool.py`).
- **Deterministic PoE 2 Tools (100% Free, Local):**
  - `backend/data/tree.json`: Full PoE 2 v1.0 Passive Skill Tree (5,422 nodes, x/y coordinates, BFS shortest-path & stat aggregation).
  - `backend/app/item_parser.py`: Deterministic PoE 2 `Ctrl+C` item DPS & resistance calculator.
  - `backend/app/tools/wiki.py`: Official `poe2wiki.net` MediaWiki + Cargo JSON API (preserves stat tables).
  - `backend/app/sessions.py`: Local SQLite database (`backend/data/sessions.db`) storing isolated **Build Environments**, chat sessions, and pinned character memory.
- **Visual Mobalytics Build Inspector (`backend/app/mobalytics_parser.py`):**
  - Extracts real PoE 2 `.avif` item artwork, skill/support gem links, and selected passive tree nodes from any `https://mobalytics.gg/poe-2/builds/...` URL via Firecrawl v2 (12-hour cache).
- **Single-Server Desktop App:** Next.js frontend is exported statically to `frontend/out` and served directly by FastAPI on `http://127.0.0.1:8765`, launched silently in a standalone Chrome/Edge `--app` window (no terminal window, no Node.js runtime needed after build).

---

## 2. Prerequisites Check

Verify all 3 runtimes are installed and logged in before proceeding:

```powershell
python --version    # Requires Python 3.11+
node --version      # Requires Node.js 20+
agy --version       # Requires Antigravity CLI (agy)
agy models          # Must list gemini-4-neon-low / medium / high (if not logged in, ask the user to run `agy login`)
```

---

## 3. Backend Setup (Python + FastAPI + Tools)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Configure `backend/.env`
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
Ensure `backend/.env` contains:
```env
AGY_BIN=agy
AGY_FAST_MODEL=gemini-4-neon-low
AGY_AUTO_MODEL=gemini-4-neon-medium
AGY_DEEP_MODEL=gemini-4-neon-high
AGY_TIMEOUT_SECONDS=120

# Optional: Required ONLY to visually extract items/images from Mobalytics build URLs (free tier available at firecrawl.dev)
FIRECRAWL_API_KEY=

# Optional
TAVILY_API_KEY=
REDIS_URL=
CACHE_TTL_SECONDS=43200
MAX_PAGE_CHARS=12000
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:8765
```
*(If the user provides a `FIRECRAWL_API_KEY`, write it into `backend/.env`. Do NOT ask for an `ANTHROPIC_API_KEY`.)*

### Ensure Latest PoE 2 Passive Skill Tree (`tree.json`)
`backend/data/tree.json` is included in the repo. To refresh it for a newer PoE 2 patch:
```powershell
.\.venv\Scripts\python.exe scripts\update_tree.py 1_0
```

### Verify Backend Tests
```powershell
.\.venv\Scripts\pytest.exe -v
```
Expected: All tests pass (`test_item_parser.py`, `test_passive_tree.py`, `test_sessions.py`).

---

## 4. Frontend Build (Static Export for Single-Server App)

From the repo root:
```powershell
cd frontend
npm install
$env:NEXT_PUBLIC_API_URL=""
npm run build
```
Expected: Static files exported cleanly into `frontend/out/`.

---

## 5. Desktop App Shortcuts (Windows — Zero Terminal Window)

Run from the repo root (adjust path if cloned somewhere other than `C:\dev\poe2-rag`):
```powershell
$RepoRoot = (Get-Location).Path
$WshShell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")) {
    $lnk = $WshShell.CreateShortcut((Join-Path $dir 'PoE 2 Oracle.lnk'))
    $lnk.TargetPath = 'wscript.exe'
    $lnk.Arguments = "`"$RepoRoot\launch_app.vbs`""
    $lnk.WorkingDirectory = $RepoRoot
    $lnk.Description = 'PoE 2 Build & Mechanics Oracle (Gemini 4 Neon)'
    $lnk.Save()
}
```

*(macOS / Linux users: start the single server with `cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765` and open `http://127.0.0.1:8765`.)*

---

## 6. Final Verification Checklist

1. Launch the app silently:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\launch_app.ps1
   ```
2. Verify health & passive tree layout endpoints:
   ```powershell
   Invoke-WebRequest -Uri http://127.0.0.1:8765/api/health -UseBasicParsing
   Invoke-WebRequest -Uri http://127.0.0.1:8765/api/passive-tree/layout -UseBasicParsing
   ```
   - `backend_engine` must be `"agy-cli"` and `agy_cli_found` must be `true`.
   - `passive_tree.nodes` must be `> 4000`.
3. To stop the background server at any time:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\stop_app.ps1
   ```
