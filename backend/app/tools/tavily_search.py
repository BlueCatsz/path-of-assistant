from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.cache import cache
from app.config import get_settings

TAVILY_SEARCH_URL = "https://api.tavily.com/search"

DOMAIN_MAP: dict[str, list[str]] = {
    "all": ["mobalytics.gg", "poe2db.tw", "www.poe2wiki.net"],
    "mobalytics": ["mobalytics.gg"],
    "poe2db": ["poe2db.tw"],
    "wiki": ["www.poe2wiki.net"],
}


async def search_poe2_web(
    query: str,
    site: str = "all",
    max_results: int = 5,
) -> dict[str, Any]:
    """Search PoE 2 authoritative sites via Tavily API with domain filtering and TTL cache."""
    settings = get_settings()
    if not settings.tavily_api_key:
        return {"error": "TAVILY_API_KEY is not configured.", "results": []}

    clean_query = query.strip()
    if not clean_query:
        return {"error": "Query cannot be empty.", "results": []}

    site_key = site.lower().strip()
    include_domains = DOMAIN_MAP.get(site_key, DOMAIN_MAP["all"])
    max_results = max(1, min(max_results, 8))

    cache_key = cache.make_key(
        "tavily_search", f"{site_key}:{max_results}:{clean_query.lower()}"
    )
    cached = await cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    payload = {
        "api_key": settings.tavily_api_key,
        "query": f"Path of Exile 2 {clean_query}" if "poe" not in clean_query.lower() and "path of exile" not in clean_query.lower() else clean_query,
        "search_depth": "advanced",
        "max_results": max_results,
        "include_domains": include_domains,
        "include_answer": False,
        "include_raw_content": False,
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(TAVILY_SEARCH_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        return {"error": f"Tavily search failed: {exc}", "results": []}

    results = []
    for item in data.get("results", []):
        url = item.get("url", "")
        domain = (urlparse(url).hostname or "").replace("www.", "")
        results.append(
            {
                "title": item.get("title", domain),
                "url": url,
                "domain": domain,
                "snippet": (item.get("content") or "")[:600],
            }
        )

    out = {"query": clean_query, "site": site_key, "results": results}
    await cache.set(cache_key, out)
    return {**out, "cached": False}
