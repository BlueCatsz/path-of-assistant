# CLAUDE.md — PoE 2 Build & Mechanics Oracle

See [`AGENTS.md`](AGENTS.md) for the full architecture map and commands, and [`SETUP.md`](SETUP.md) for complete setup instructions.

## Claude Code Skill
Use [`.claude/skills/poe2-oracle/SKILL.md`](.claude/skills/poe2-oracle/SKILL.md) whenever working with PoE 2 passive tree pathing, wiki/Cargo lookups, PoB2 imports, or item DPS parsing.

## Core Rules
- `main` uses the local `agy` CLI (`Gemini 4 Neon`) and free local PoE 2 engines — do **not** configure `ANTHROPIC_API_KEY` here (the Claude API + Docker version is on the `api-web` branch).
- Always run backend pytest (`backend/.venv/Scripts/pytest.exe -v` on Windows or `backend/.venv/bin/pytest -v` on macOS/Linux) after editing `backend/`.
- Rebuild the static frontend (`NEXT_PUBLIC_API_URL="" npm run build` in `frontend/`) after editing `frontend/` so the single-server desktop app serves the updated UI.
- Never commit `backend/.env` or `backend/data/sessions.db`.
