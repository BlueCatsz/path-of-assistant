from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.cache import cache
from app.config import get_settings

logger = logging.getLogger(__name__)

ALLOWED_HOSTS = {
    "poe2db.tw",
    "www.poe2db.tw",
    "mobalytics.gg",
    "www.mobalytics.gg",
    "poe2wiki.net",
    "www.poe2wiki.net",
}

FIRECRAWL_SCRAPE_URL = "https://api.firecrawl.dev/v1/scrape"
EXCESS_NEWLINES_RE = re.compile(r"\n{3,}")


def _validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http/https URLs are allowed.")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise ValueError(
            f"Domain '{host}' is not allowed. Permitted domains: poe2db.tw, mobalytics.gg, poe2wiki.net."
        )
    return parsed.geturl()


PRIORITY_SECTION_KEYWORDS = (
    "gear",
    "equipment",
    "weapon",
    "bow",
    "quiver",
    "item",
    "stat",
    "priority",
    "skill",
    "gem",
    "spirit",
    "endgame",
    "modifier",
    "unique",
)


def _clean_markdown(
    text: str, max_chars: int, focus_hint: str | None = None
) -> tuple[str, bool]:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("![") and stripped.endswith(")") and len(stripped) < 250:
            continue
        lines.append(line)
    cleaned = EXCESS_NEWLINES_RE.sub("\n\n", "\n".join(lines)).strip()
    if len(cleaned) <= max_chars:
        return cleaned, False

    # Section-aware extraction: keep intro + prioritize gear/skill/focus sections
    sections = re.split(r"(?=\n#{1,3}\s)", cleaned)
    if len(sections) <= 1:
        return cleaned[:max_chars] + "\n\n[...truncated for token budget]", True

    hint_words = [
        w.lower()
        for w in re.findall(r"[a-zA-Z0-9]+", focus_hint or "")
        if len(w) >= 3
    ]
    keywords = set(PRIORITY_SECTION_KEYWORDS) | set(hint_words)

    intro = sections[0][:3500]
    scored_sections: list[tuple[int, int, str]] = []
    for idx, sec in enumerate(sections[1:], start=1):
        heading = sec.splitlines()[0].lower() if sec.splitlines() else ""
        score = sum(2 for kw in keywords if kw in heading) + sum(
            1 for kw in hint_words if kw in sec[:400].lower()
        )
        scored_sections.append((score, idx, sec))

    # Pick highest-relevance sections first, then restore document order
    scored_sections.sort(key=lambda item: (-item[0], item[1]))
    chosen: list[tuple[int, str]] = []
    budget = max_chars - len(intro) - 100
    for _score, idx, sec in scored_sections:
        if budget <= 0:
            break
        snippet = sec[:budget] if len(sec) > budget else sec
        chosen.append((idx, snippet))
        budget -= len(snippet) + 2

    chosen.sort(key=lambda item: item[0])
    combined = intro + "\n\n" + "\n\n".join(sec for _, sec in chosen)
    return combined.strip() + "\n\n[...section-filtered for token budget]", True


async def _fetch_via_firecrawl(url: str, api_key: str) -> tuple[str, str | None]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "url": url,
        "formats": ["markdown"],
        "onlyMainContent": True,
        "waitFor": 1500,
    }
    async with httpx.AsyncClient(timeout=35.0, headers=headers) as client:
        resp = await client.post(FIRECRAWL_SCRAPE_URL, json=body)
        resp.raise_for_status()
        data = resp.json()

    if not data.get("success"):
        raise RuntimeError(data.get("error") or "Firecrawl returned unsuccessful response")

    doc = data.get("data") or {}
    markdown = doc.get("markdown") or ""
    title = (doc.get("metadata") or {}).get("title")
    return markdown, title


async def _fetch_via_jina(url: str, api_key: str) -> tuple[str, str | None]:
    headers = {
        "Accept": "text/markdown",
        "User-Agent": "PoE2BuildAssistant/1.0",
        "X-Return-Format": "markdown",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    async with httpx.AsyncClient(timeout=25.0, headers=headers, follow_redirects=True) as client:
        resp = await client.get(f"https://r.jina.ai/{url}")
        resp.raise_for_status()
        return resp.text, None


async def read_poe2_page(url: str, focus_hint: str | None = None) -> dict[str, Any]:
    """Fetch a JS-rendered or data-heavy PoE 2 page as clean Markdown (Firecrawl primary, Jina fallback)."""
    try:
        validated_url = _validate_url(url)
    except ValueError as exc:
        return {"error": str(exc), "url": url}

    settings = get_settings()
    cache_key = cache.make_key("page_md", validated_url)
    cached = await cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    raw_md = ""
    page_title: str | None = None
    provider = "firecrawl"

    if settings.firecrawl_api_key:
        try:
            raw_md, page_title = await _fetch_via_firecrawl(
                validated_url, settings.firecrawl_api_key
            )
        except Exception as exc:
            logger.warning("Firecrawl failed for %s (%s); falling back to Jina Reader.", validated_url, exc)

    if not raw_md:
        provider = "jina"
        try:
            raw_md, page_title = await _fetch_via_jina(validated_url, settings.jina_api_key)
        except httpx.HTTPError as exc:
            return {
                "error": f"Failed to read page via Firecrawl and Jina Reader: {exc}",
                "url": validated_url,
            }

    cleaned, truncated = _clean_markdown(raw_md, settings.max_page_chars, focus_hint=focus_hint)
    payload: dict[str, Any] = {
        "url": validated_url,
        "title": page_title,
        "provider": provider,
        "content": cleaned,
        "truncated": truncated,
    }
    if focus_hint:
        payload["focus_hint"] = focus_hint

    await cache.set(cache_key, payload)
    return {**payload, "cached": False}
