from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "sessions.db"


def default_character_memory() -> dict[str, Any]:
    return {
        "class_name": "",
        "ascendancy": "",
        "level_or_stage": "",
        "main_skills": [],
        "equipped_items": [],
        "passive_nodes": [],
        "notes": "",
    }


class SessionStore:
    """Lightweight SQLite store for persistent personal PoE 2 chat sessions and build memory."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    character_memory TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at)"
            )

    def _row_to_session(self, row: sqlite3.Row, include_messages: bool = False) -> dict[str, Any]:
        try:
            mem = json.loads(row["character_memory"])
        except Exception:
            mem = default_character_memory()
        merged_mem = {**default_character_memory(), **mem}

        out: dict[str, Any] = {
            "id": row["id"],
            "title": row["title"],
            "character_memory": merged_mem,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if include_messages:
            out["messages"] = self.get_messages(row["id"])
        return out

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
        return [self._row_to_session(r, include_messages=False) for r in rows]

    def create_session(
        self, title: str = "New Build Session", character_memory: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        now = time.time()
        sid = str(uuid.uuid4())
        mem = {**default_character_memory(), **(character_memory or {})}
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (id, title, character_memory, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (sid, title.strip() or "New Build Session", json.dumps(mem, ensure_ascii=False), now, now),
            )
        return self.get_session(sid, include_messages=True)  # type: ignore[return-value]

    def get_session(self, session_id: str, include_messages: bool = True) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        return self._row_to_session(row, include_messages=include_messages)

    def update_session(
        self,
        session_id: str,
        title: str | None = None,
        character_memory: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_session(session_id, include_messages=False)
        if not existing:
            return None

        new_title = title.strip() if title is not None and title.strip() else existing["title"]
        new_mem = (
            {**default_character_memory(), **character_memory}
            if character_memory is not None
            else existing["character_memory"]
        )
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET title = ?, character_memory = ?, updated_at = ? WHERE id = ?",
                (new_title, json.dumps(new_mem, ensure_ascii=False), now, session_id),
            )
        return self.get_session(session_id, include_messages=True)

    def delete_session(self, session_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return cur.rowcount > 0

    def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, sources_json, created_at FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
        msgs = []
        for r in rows:
            try:
                sources = json.loads(r["sources_json"])
            except Exception:
                sources = []
            msgs.append(
                {
                    "id": r["id"],
                    "role": r["role"],
                    "content": r["content"],
                    "sources": sources,
                    "created_at": r["created_at"],
                }
            )
        return msgs

    def append_message(
        self,
        session_id: str,
        role: str,
        content: str,
        sources: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        mid = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (id, session_id, role, content, sources_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (mid, session_id, role, content, json.dumps(sources or [], ensure_ascii=False), now),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        return {
            "id": mid,
            "role": role,
            "content": content,
            "sources": sources or [],
            "created_at": now,
        }

    def merge_auto_memory(
        self,
        session_id: str,
        *,
        class_name: str | None = None,
        ascendancy: str | None = None,
        passive_nodes: list[str] | None = None,
        parsed_items: list[dict[str, Any]] | None = None,
        user_text_for_title: str | None = None,
    ) -> dict[str, Any] | None:
        """Deterministically merge newly detected class, ascendancy, passives, and Ctrl+C items into session memory."""
        session = self.get_session(session_id, include_messages=False)
        if not session:
            return None

        mem = dict(session["character_memory"])
        changed = False

        if class_name and not mem.get("class_name"):
            mem["class_name"] = class_name
            changed = True
        if ascendancy and not mem.get("ascendancy"):
            mem["ascendancy"] = ascendancy
            changed = True

        if passive_nodes:
            existing_nodes = list(mem.get("passive_nodes") or [])
            existing_lower = {n.lower() for n in existing_nodes}
            for node in passive_nodes:
                if node.lower() not in existing_lower:
                    existing_nodes.append(node)
                    existing_lower.add(node.lower())
                    changed = True
            mem["passive_nodes"] = existing_nodes[:30]

        if parsed_items:
            existing_items = list(mem.get("equipped_items") or [])
            by_name = {
                (it.get("name") or it.get("base_type") or "").lower(): idx
                for idx, it in enumerate(existing_items)
                if isinstance(it, dict)
            }
            for item in parsed_items:
                label = (item.get("name") or item.get("base_type") or "Item").strip()
                compact = {
                    "name": label,
                    "item_class": item.get("item_class"),
                    "rarity": item.get("rarity"),
                    "base_type": item.get("base_type"),
                    "dps": item.get("dps"),
                    "resistances": item.get("resistances"),
                    "highlights": item.get("highlights"),
                    "mods": (item.get("mods") or [])[:8],
                }
                key = label.lower()
                if key in by_name:
                    existing_items[by_name[key]] = compact
                else:
                    existing_items.append(compact)
                    by_name[key] = len(existing_items) - 1
                changed = True
            mem["equipped_items"] = existing_items[:15]

        # Auto-title new default sessions on first message
        new_title = None
        if session["title"] in {"New Build Session", "Yeni Build Oturumu"} and user_text_for_title:
            first_line = user_text_for_title.split("Item Class:")[0].strip().splitlines()[0]
            clean_title = " ".join(first_line.split())[:46]
            if clean_title:
                new_title = clean_title
                changed = True

        if changed:
            return self.update_session(session_id, title=new_title, character_memory=mem)
        return session


session_store = SessionStore()
