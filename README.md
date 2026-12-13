# PoE 2 Build & Mechanics Oracle

A live agentic retrieval assistant for **Path of Exile 2** powered by **Claude API**, **FastAPI**, and **Next.js**. No vector database or background scraper required.

## Live Sources
- **poe2wiki.net** — Official MediaWiki JSON API (fast, free, cached).
- **poe2db.tw** — Live search + Jina Reader Markdown extraction for exact gem/item/mod values.
- **mobalytics.gg/poe-2/builds** — Live search + Jina Reader extraction for side-by-side build comparisons.
- **Deterministic PoE 2 Item Parser** — Computes exact pDPS, eDPS, Total DPS, Crit, and Resistances from in-game `Ctrl+C` item text before Claude analyzes it.

## Quick Start (Local Development)

### 1. Backend (FastAPI)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Edit backend\.env and set ANTHROPIC_API_KEY
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (Next.js)
```powershell
cd frontend
npm install
copy .env.example .env.local
npm run dev
```

Open `http://localhost:3000`.

## Production Deployment (Docker + Cloudflare Tunnel)

1. Configure `backend/.env`:
   ```env
   ANTHROPIC_API_KEY=sk-ant-...
   CORS_ORIGINS=https://poe2.yourdomain.com
   ```
2. Build and start the stack (includes Redis 12h TTL cache):
   ```powershell
   $env:NEXT_PUBLIC_API_URL="https://api-poe2.yourdomain.com"
   docker compose up -d --build
   ```
3. In **Cloudflare Zero Trust → Networks → Tunnels**, map:
   - `poe2.yourdomain.com` → `http://localhost:3000`
   - `api-poe2.yourdomain.com` → `http://localhost:8000`
