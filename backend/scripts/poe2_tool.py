"""Deterministic PoE 2 CLI tools exposed to Gemini 4 Neon via agy CLI.

Usage (from backend/):
  python scripts/poe2_tool.py wiki-search "<query>"
  python scripts/poe2_tool.py wiki-page "<exact title>"
  python scripts/poe2_tool.py items [--name ...] [--item-class ...] [--rarity ...] [--stat ...]
  python scripts/poe2_tool.py skills [--name ...] [--weapon ...] [--stat ...]
  python scripts/poe2_tool.py tree-search [--query ...] [--type all|keystone|notable|ascendancy|small] [--class ...] [--ascendancy ...]
  python scripts/poe2_tool.py tree-path --start <ClassOrNode> --targets <Node1> [Node2 ...]
  python scripts/poe2_tool.py tree-nearby --anchor <ClassOrNode> [--max-distance 8] [--filter ...]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.passive_tree import get_passive_tree
from app.tools.wiki import (
    get_poe2_wiki_page,
    query_poe2_items,
    query_poe2_skills,
    search_poe2_wiki,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="PoE 2 deterministic data & graph tools")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ws = sub.add_parser("wiki-search")
    p_ws.add_argument("query")
    p_ws.add_argument("--limit", type=int, default=5)

    p_wp = sub.add_parser("wiki-page")
    p_wp.add_argument("title")

    p_it = sub.add_parser("items")
    p_it.add_argument("--name", default=None)
    p_it.add_argument("--item-class", default=None)
    p_it.add_argument("--rarity", default=None)
    p_it.add_argument("--stat", default=None)
    p_it.add_argument("--limit", type=int, default=8)

    p_sk = sub.add_parser("skills")
    p_sk.add_argument("--name", default=None)
    p_sk.add_argument("--weapon", default=None)
    p_sk.add_argument("--stat", default=None)
    p_sk.add_argument("--limit", type=int, default=8)

    p_ts = sub.add_parser("tree-search")
    p_ts.add_argument("--query", default=None)
    p_ts.add_argument("--type", default="all", choices=["all", "keystone", "notable", "ascendancy", "small"])
    p_ts.add_argument("--class-origin", dest="class_origin", default=None)
    p_ts.add_argument("--ascendancy", default=None)
    p_ts.add_argument("--limit", type=int, default=12)

    p_tp = sub.add_parser("tree-path")
    p_tp.add_argument("--start", required=True)
    p_tp.add_argument("--targets", nargs="+", required=True)

    p_tn = sub.add_parser("tree-nearby")
    p_tn.add_argument("--anchor", required=True)
    p_tn.add_argument("--max-distance", type=int, default=8)
    p_tn.add_argument("--filter", dest="stat_filter", default=None)
    p_tn.add_argument("--limit", type=int, default=12)

    args = parser.parse_args()

    if args.cmd == "wiki-search":
        out = asyncio.run(search_poe2_wiki(args.query, limit=args.limit))
    elif args.cmd == "wiki-page":
        out = asyncio.run(get_poe2_wiki_page(args.title))
    elif args.cmd == "items":
        out = asyncio.run(
            query_poe2_items(
                name=args.name,
                item_class=args.item_class,
                rarity=args.rarity,
                stat_contains=args.stat,
                limit=args.limit,
            )
        )
    elif args.cmd == "skills":
        out = asyncio.run(
            query_poe2_skills(
                name=args.name,
                item_class_restriction=args.weapon,
                stat_contains=args.stat,
                limit=args.limit,
            )
        )
    elif args.cmd == "tree-search":
        out = get_passive_tree().search_nodes(
            query=args.query,
            node_type=args.type,
            class_origin=args.class_origin,
            ascendancy=args.ascendancy,
            limit=args.limit,
        )
    elif args.cmd == "tree-path":
        out = get_passive_tree().plan_path(start=args.start, targets=args.targets)
    elif args.cmd == "tree-nearby":
        out = get_passive_tree().find_nearby_notables(
            anchor=args.anchor,
            max_distance=args.max_distance,
            stat_filter=args.stat_filter,
            limit=args.limit,
        )
    else:
        out = {"error": "Unknown command"}

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
