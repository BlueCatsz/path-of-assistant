# PoE 2 Build & Mechanics Oracle (`agy-neon` Personal Branch)

Personal local setup powered by **Gemini 4 Neon via `agy` CLI** — zero `ANTHROPIC_API_KEY` required!

- **Models:** `Fast` → `gemini-4-neon-low` | `Auto` → `gemini-4-neon-medium` | `Deep` → `gemini-4-neon-high`
- **Live Grounding:** Deterministic PoE 2 Passive Tree v1.0 graph engine + `Ctrl+C` Item DPS Parser + `poe2wiki.net` (MediaWiki + Cargo API) + optional `+ Mobalytics`.

## Run Locally

1. Make sure `agy` CLI is logged in (`agy login` / `agy models`).
2. Start backend:
   ```powershell
   cd backend
   .\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
   ```
3. Start frontend:
   ```powershell
   cd frontend
   npm run dev
   ```
4. Open `http://localhost:3000`.
