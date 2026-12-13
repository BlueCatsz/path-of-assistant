from __future__ import annotations

import json
import logging
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent import stream_poe2_chat
from app.cache import cache
from app.config import get_settings
from app.item_parser import parse_poe2_items
from app.passive_tree import get_passive_tree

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
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=30)
    mode: Literal["auto", "fast", "deep"] = "auto"
    sources_mode: Literal["full", "wiki_only"] = "wiki_only"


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


@app.post("/api/parse-item")
async def parse_item_endpoint(req: ParseItemRequest):
    items = parse_poe2_items(req.raw_text)
    return {"count": len(items), "items": items}


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    history = [m.model_dump() for m in req.messages]

    async def event_generator():
        async for event in stream_poe2_chat(
            history=history, mode=req.mode, sources_mode=req.sources_mode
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
