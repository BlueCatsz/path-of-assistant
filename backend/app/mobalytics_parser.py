from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.cache import cache
from app.config import get_settings
from app.passive_tree import get_passive_tree

logger = logging.getLogger(__name__)

FIRECRAWL_V2_URL = "https://api.firecrawl.dev/v2/scrape"

SLOT_LABELS_TR: dict[str, str] = {
    "mainHand": "Ana Silah",
    "offHand": "İkincil / Quiver",
    "helmet": "Kask",
    "body": "Zırh",
    "gloves": "Eldiven",
    "boots": "Bot",
    "amulet": "Kolye",
    "belt": "Kemer",
    "leftRing": "Sol Yüzük",
    "rightRing": "Sağ Yüzük",
    "extraRing": "Ekstra Yüzük",
    "flask1": "Flask 1",
    "flask2": "Flask 2",
    "charm1": "Charm 1",
    "charm2": "Charm 2",
    "charm3": "Charm 3",
}

SLOT_ORDER = list(SLOT_LABELS_TR.keys())

PRELOADED_RE = re.compile(
    r"window\.__PRELOADED_STATE__\s*=\s*(\{.*?\});?\s*</script>", re.S
)


def _validate_mobalytics_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Geçerli bir https://mobalytics.gg/poe-2/builds/... linki gir.")
    host = (parsed.hostname or "").lower()
    if host not in {"mobalytics.gg", "www.mobalytics.gg"}:
        raise ValueError("Sadece mobalytics.gg linkleri desteklenir.")
    if "/poe-2/" not in parsed.path.lower():
        raise ValueError("Link bir Path of Exile 2 (poe-2) build sayfası olmalıdır.")
    return parsed.geturl()


def _extract_slug_label(slug: str | None) -> str:
    if not slug:
        return ""
    return slug.replace("-", " ").replace("_", " ").strip().title()


def _extract_item(slot: str, slot_data: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(slot_data, dict):
        return None
    # PoE 2 weapons (mainHand / offHand) are nested under weapon sets: set1 / set2
    if "set1" in slot_data and isinstance(slot_data["set1"], dict):
        slot_data = slot_data["set1"]
    elif "set2" in slot_data and isinstance(slot_data["set2"], dict):
        slot_data = slot_data["set2"]
    common = slot_data.get("commonItem") or slot_data.get("uniqueItem") or slot_data
    if not isinstance(common, dict):
        return None

    name = common.get("name") or _extract_slug_label(common.get("slug"))
    icon_url = common.get("iconURL") or common.get("iconUrl") or ""
    if not name and not icon_url:
        return None

    is_unique = bool(common.get("isUnique"))
    stats: list[str] = []
    for st in common.get("stats") or []:
        if isinstance(st, dict):
            sname = st.get("name") or ""
            sval = st.get("value") or ""
            if sname or sval:
                stats.append(f"{sname}: {sval}".strip(": "))
        elif isinstance(st, str):
            stats.append(st)

    modifiers: list[str] = []
    for field in ("modifiers", "explicitDescriptions", "implicitDescriptions"):
        raw_mods = common.get(field) or []
        for m in raw_mods:
            if isinstance(m, str) and m.strip():
                modifiers.append(m.strip())
            elif isinstance(m, dict):
                txt = m.get("text") or m.get("description") or m.get("name")
                if txt:
                    modifiers.append(str(txt).strip())

    runes: list[str] = []
    for rn in slot_data.get("runes") or []:
        if isinstance(rn, dict):
            rname = rn.get("name") or _extract_slug_label(rn.get("slug"))
            if rname:
                runes.append(rname)
        elif isinstance(rn, str):
            runes.append(rn)

    return {
        "slot": slot,
        "slot_label": SLOT_LABELS_TR.get(slot, slot),
        "name": name or "Bilinmeyen Item",
        "slug": common.get("slug") or "",
        "item_class": _extract_slug_label(common.get("itemClassSlug")),
        "is_unique": is_unique,
        "rarity": "Unique" if is_unique else "Rare / Base",
        "icon_url": icon_url,
        "stats": stats,
        "modifiers": modifiers,
        "runes": runes,
    }


def _extract_skills(skill_gems_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(skill_gems_data, dict):
        return []
    out: list[dict[str, Any]] = []
    for g in skill_gems_data.get("gems") or []:
        if not isinstance(g, dict):
            continue
        active = g.get("activeSkill") or {}
        if not isinstance(active, dict):
            continue
        name = active.get("name") or _extract_slug_label(active.get("gemSlug"))
        if not name or name.lower() in {"punch", "bow shot"}:
            continue
        icon_url = active.get("iconURL") or active.get("gemIconURL") or ""
        supports: list[dict[str, str]] = []
        for sub in g.get("subSkills") or []:
            if not isinstance(sub, dict):
                continue
            sname = sub.get("name") or _extract_slug_label(sub.get("gemSlug"))
            if sname:
                supports.append(
                    {
                        "name": sname,
                        "icon_url": sub.get("iconURL") or sub.get("gemIconURL") or "",
                    }
                )
        out.append(
            {
                "name": name,
                "icon_url": icon_url,
                "gem_icon_url": active.get("gemIconURL") or "",
                "supports": supports,
            }
        )
    return out


def _resolve_passive_nodes(passive_tree_data: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(passive_tree_data, dict):
        return {"total_selected": 0, "selected_ids": [], "keystones": [], "notables": []}
    main_tree = passive_tree_data.get("mainTree") or {}
    slugs = main_tree.get("selectedSlugs") or []
    if not isinstance(slugs, list) or not slugs:
        return {"total_selected": 0, "selected_ids": [], "keystones": [], "notables": []}

    tree = get_passive_tree()
    selected_ids: list[str] = []
    keystones: list[dict[str, Any]] = []
    notables: list[dict[str, Any]] = []

    for slug in slugs:
        nid = str(slug).replace("node-", "").strip()
        selected_ids.append(nid)
        node = tree.nodes.get(nid)
        if not node:
            continue
        if node.get("isKeystone"):
            keystones.append({"id": nid, "name": node["name"], "stats": node.get("stats", [])})
        elif node.get("isNotable"):
            notables.append({"id": nid, "name": node["name"], "stats": node.get("stats", [])})

    return {
        "total_selected": len(slugs),
        "selected_ids": selected_ids,
        "keystones": keystones,
        "notables": notables[:40],
    }


def _collect_rich_text(content_blocks: list[Any]) -> str:
    snippets: list[str] = []
    for blk in content_blocks:
        if not isinstance(blk, dict):
            continue
        if blk.get("__typename") == "NgfDocumentCmWidgetRichTextSimplifiedV2":
            d = blk.get("data") or {}
            title = d.get("title") or ""
            body = d.get("simplifiedContent") or ""
            if isinstance(body, str) and body.strip():
                clean_body = re.sub(r"<[^>]+>", " ", body)
                clean_body = " ".join(clean_body.split())[:800]
                snippets.append(f"**{title}:** {clean_body}" if title else clean_body)
    return "\n".join(snippets)[:3500]


def parse_mobalytics_html(html: str, url: str) -> dict[str, Any]:
    """Parse structured PoE 2 build, equipment artwork, skill gems, and passives from Mobalytics HTML."""
    match = PRELOADED_RE.search(html)
    if not match:
        raise ValueError("Could not find build data (__PRELOADED_STATE__) on this Mobalytics page.")

    state = json.loads(match.group(1))
    queries = (
        state.get("poe2State", {})
        .get("apollo", {})
        .get("graphqlV2", {})
        .get("queries", [])
    )

    doc: dict[str, Any] | None = None
    for q in queries:
        data_list = (q.get("state") or {}).get("data") or []
        if isinstance(data_list, list):
            for entry in data_list:
                if not isinstance(entry, dict):
                    continue
                ug = (
                    entry.get("game", {})
                    .get("documents", {})
                    .get("userGeneratedDocumentBySlug", {})
                    .get("data")
                )
                if isinstance(ug, dict) and ug.get("data"):
                    doc = ug
                    break
        if doc:
            break

    if not doc:
        raise ValueError("No valid PoE 2 Mobalytics build document was found at this URL (404 or empty page).")

    doc_data = doc.get("data") or {}
    content_blocks = doc.get("content") or []

    # Map variant IDs to titles from NgfDocumentCmWidgetContentVariantsV1
    variant_titles: dict[str, str] = {}
    for blk in content_blocks:
        if isinstance(blk, dict) and blk.get("__typename") == "NgfDocumentCmWidgetContentVariantsV1":
            for cv in (blk.get("data") or {}).get("childrenVariants") or []:
                if isinstance(cv, dict) and cv.get("id"):
                    variant_titles[str(cv["id"])] = cv.get("title") or "Default"

    raw_variants = (doc_data.get("buildVariants") or {}).get("values") or []
    variants: list[dict[str, Any]] = []
    for idx, v in enumerate(raw_variants):
        if not isinstance(v, dict):
            continue
        vid = str(v.get("id") or f"v{idx}")
        vtitle = variant_titles.get(vid) or (f"Varyant {idx + 1}" if len(raw_variants) > 1 else "Ana Build")

        eq = v.get("equipment") or {}
        items: list[dict[str, Any]] = []
        if isinstance(eq, dict):
            for slot in SLOT_ORDER:
                if eq.get(slot):
                    extracted = _extract_item(slot, eq[slot])
                    if extracted:
                        items.append(extracted)

        skills = _extract_skills(v.get("skillGems"))
        gem_reqs = (v.get("skillGems") or {}).get("gemRequirements") or {}
        passives = _resolve_passive_nodes(v.get("passiveTree"))

        variants.append(
            {
                "id": vid,
                "title": vtitle,
                "items": items,
                "skills": skills,
                "gem_requirements": gem_reqs,
                "passives": passives,
            }
        )

    tags = [
        t.get("name")
        for t in (doc.get("tags") or {}).get("data", [])
        if isinstance(t, dict) and t.get("name")
    ]
    author = (doc.get("author") or {}).get("name") or ""
    build_title = (
        doc_data.get("name")
        or (doc.get("seo") or {}).get("title")
        or _extract_slug_label(doc.get("slugifiedName"))
        or "Mobalytics PoE 2 Build"
    )

    return {
        "url": url,
        "title": build_title,
        "author": author,
        "tags": tags,
        "guide_notes": _collect_rich_text(content_blocks),
        "variants": variants,
    }


async def fetch_and_parse_mobalytics_build(url: str) -> dict[str, Any]:
    """Fetch a Mobalytics PoE 2 build URL via Firecrawl v2 (with 12h TTL cache) and parse structured items/skills/passives."""
    validated_url = _validate_mobalytics_url(url)
    cache_key = cache.make_key("moba_build_v1", validated_url)
    cached = await cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    settings = get_settings()
    if not settings.firecrawl_api_key:
        raise ValueError(
            "Mobalytics build sayfalarını görselleriyle çekmek için backend/.env içinde FIRECRAWL_API_KEY tanımlı olmalıdır."
        )

    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(
            FIRECRAWL_V2_URL,
            headers={
                "Authorization": f"Bearer {settings.firecrawl_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "url": validated_url,
                "formats": ["rawHtml"],
                "waitFor": 2000,
            },
        )
        resp.raise_for_status()
        payload = resp.json()

    html = (payload.get("data") or {}).get("rawHtml") or ""
    if not html:
        raise ValueError("Firecrawl sayfadan HTML döndüremedi.")

    parsed = parse_mobalytics_html(html, validated_url)
    await cache.set(cache_key, parsed)
    return {**parsed, "cached": False}
