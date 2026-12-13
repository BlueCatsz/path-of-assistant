from __future__ import annotations

import json
import logging
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent import stream_poe2_chat
from app.cache import cache
from app.config import get_settings
from app.item_parser import parse_poe2_items
from app.mobalytics_parser import fetch_and_parse_mobalytics_build
from app.passive_tree import get_passive_tree
from app.sessions import session_store

logging.basicConfig(level=logging.INFO)
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await cache.close()


app = FastAPI(
    title="PoE 2 Live Build & Wiki Assistant API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=25000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=50)
    mode: Literal["auto", "fast", "deep"] = "auto"
    sources_mode: Literal["full", "wiki_only"] = "wiki_only"
    session_id: str | None = None
    attached_elements: list[dict] | None = None
    loaded_build: dict | None = None


class ParseMobalyticsRequest(BaseModel):
    url: str = Field(..., min_length=10, max_length=500)
    session_id: str | None = None


class CreateSessionRequest(BaseModel):
    title: str = "New Build Session"
    character_memory: dict | None = None


class UpdateSessionRequest(BaseModel):
    title: str | None = None
    character_memory: dict | None = None


class ParseItemRequest(BaseModel):
    raw_text: str = Field(..., min_length=1, max_length=20000)


@app.get("/api/health")
async def health():
    tree = get_passive_tree()
    return {
        "status": "ok",
        "backend_engine": "agy-cli",
        "agy_cli_found": bool(shutil.which(settings.agy_bin)),
        "tavily_configured": bool(settings.tavily_api_key),
        "firecrawl_configured": bool(settings.firecrawl_api_key),
        "redis_configured": bool(settings.redis_url),
        "passive_tree": {
            "version": tree.version,
            "nodes": len(tree.nodes),
        },
        "models": {
            "fast": settings.agy_fast_model,
            "auto": settings.agy_auto_model,
            "deep": settings.agy_deep_model,
        },
    }


@app.get("/api/passive-tree/layout")
async def passive_tree_layout_endpoint():
    """Return compact x/y coordinates, types, and edges for the interactive PoE 2 Passive Skill Tree canvas."""
    tree = get_passive_tree()
    nodes_out = []
    edges_out = []
    seen_edges: set[tuple[str, str]] = set()
    valid_ids: set[str] = set()

    for nid, n in tree.nodes.items():
        if n.get("isOnlyImage") or n.get("ascendancyName"):
            continue
        x, y = n.get("x"), n.get("y")
        if x is None or y is None:
            continue
        valid_ids.add(nid)
        ntype = (
            "keystone"
            if n.get("isKeystone")
            else (
                "notable"
                if n.get("isNotable")
                else (
                    "jewel"
                    if n.get("isJewelSocket")
                    else ("start" if n.get("classesStart") else "small")
                )
            )
        )
        nodes_out.append(
            {
                "id": nid,
                "x": x,
                "y": y,
                "t": ntype,
                "n": n.get("name") or "",
                "s": (n.get("stats") or [])[:4],
            }
        )

    for nid in valid_ids:
        for nb in tree.nodes[nid].get("neighbors") or []:
            if nb not in valid_ids:
                continue
            edge = (nid, nb) if nid < nb else (nb, nid)
            if edge not in seen_edges:
                seen_edges.add(edge)
                edges_out.append([edge[0], edge[1]])

    return {
        "version": tree.version,
        "nodes": nodes_out,
        "edges": edges_out,
    }


@app.post("/api/parse-item")
async def parse_item_endpoint(req: ParseItemRequest):
    items = parse_poe2_items(req.raw_text)
    return {"count": len(items), "items": items}


@app.get("/api/sessions")
async def list_sessions_endpoint():
    return {"sessions": session_store.list_sessions()}


@app.post("/api/sessions")
async def create_session_endpoint(req: CreateSessionRequest):
    return session_store.create_session(
        title=req.title, character_memory=req.character_memory
    )


@app.get("/api/sessions/{session_id}")
async def get_session_endpoint(session_id: str):
    session = session_store.get_session(session_id, include_messages=True)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.patch("/api/sessions/{session_id}")
async def update_session_endpoint(session_id: str, req: UpdateSessionRequest):
    session = session_store.update_session(
        session_id, title=req.title, character_memory=req.character_memory
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.delete("/api/sessions/{session_id}")
async def delete_session_endpoint(session_id: str):
    deleted = session_store.delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True}


@app.post("/api/mobalytics/parse")
async def parse_mobalytics_endpoint(req: ParseMobalyticsRequest):
    try:
        build = await fetch_and_parse_mobalytics_build(req.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Mobalytics sayfası okunamadı: {exc}")

    if req.session_id:
        session = session_store.get_session(req.session_id, include_messages=False)
        if session:
            mem = dict(session["character_memory"])
            mem["mobalytics_build_url"] = build["url"]
            mem["mobalytics_build_title"] = build["title"]
            session_store.update_session(req.session_id, character_memory=mem)

    return build


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    history = [m.model_dump() for m in req.messages]

    async def event_generator():
        async for event in stream_poe2_chat(
            history=history,
            mode=req.mode,
            sources_mode=req.sources_mode,
            session_id=req.session_id,
            attached_elements=req.attached_elements,
            loaded_build=req.loaded_build,
        ):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# Serve static exported Next.js frontend when running as a single-server desktop app
FRONTEND_OUT_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "out"
if FRONTEND_OUT_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_OUT_DIR), html=True), name="frontend")
