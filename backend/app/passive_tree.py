from __future__ import annotations

import json
import re
from collections import deque
from functools import lru_cache
from pathlib import Path
from typing import Any

TREE_JSON_PATH = Path(__file__).resolve().parent.parent / "data" / "tree.json"

NUMBER_TOKEN_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)")


def _aggregate_stats(stat_lines: list[str]) -> list[str]:
    """Deterministically sum identical numeric passive stat templates across allocated nodes."""
    grouped: dict[str, list[float]] = {}
    template_order: list[str] = []
    non_numeric: list[str] = []

    for line in stat_lines:
        clean = " ".join(line.split())
        if not clean:
            continue
        nums = NUMBER_TOKEN_RE.findall(clean)
        if len(nums) == 1:
            template = NUMBER_TOKEN_RE.sub("{N}", clean, count=1)
            if template not in grouped:
                grouped[template] = []
                template_order.append(template)
            grouped[template].append(float(nums[0]))
        else:
            if clean not in non_numeric:
                non_numeric.append(clean)

    summary: list[str] = []
    for tpl in template_order:
        total = sum(grouped[tpl])
        formatted_num = str(int(total)) if total.is_integer() else f"{total:.2f}".rstrip("0").rstrip(".")
        if tpl.startswith("{N}") and total > 0 and any(
            line.strip().startswith("+") for line in stat_lines if NUMBER_TOKEN_RE.sub("{N}", " ".join(line.split()), count=1) == tpl
        ):
            formatted_num = f"+{formatted_num}"
        summary.append(tpl.replace("{N}", formatted_num))

    summary.extend(non_numeric)
    return summary


class PassiveTreeEngine:
    """Deterministic PoE 2 passive skill tree search, BFS pathing, and stat aggregation engine."""

    def __init__(self, tree_path: Path = TREE_JSON_PATH) -> None:
        if not tree_path.exists():
            raise FileNotFoundError(
                f"Passive tree data not found at {tree_path}. Run `python scripts/update_tree.py`."
            )
        raw = json.loads(tree_path.read_text(encoding="utf-8"))
        self.version: str = raw.get("version", "unknown")
        self.classes: list[dict[str, Any]] = raw.get("classes", [])
        self.nodes: dict[str, dict[str, Any]] = raw.get("nodes", {})

        self.class_start_ids: dict[str, str] = {}
        self.ascendancy_to_class: dict[str, str] = {}
        self._name_to_ids: dict[str, list[str]] = {}
        self._dist_cache: dict[str, dict[str, int]] = {}

        for c in self.classes:
            cname = (c.get("name") or "").strip().lower()
            for asc in c.get("ascendancies") or []:
                if asc:
                    self.ascendancy_to_class[asc.strip().lower()] = cname

        for nid, node in self.nodes.items():
            for cname in node.get("classesStart") or []:
                self.class_start_ids[cname.strip().lower()] = nid

            name = (node.get("name") or "").strip()
            if name and not node.get("isOnlyImage"):
                self._name_to_ids.setdefault(name.lower(), []).append(nid)

    def _is_traversable_main(self, nid: str) -> bool:
        node = self.nodes.get(nid)
        if not node:
            return False
        if node.get("isOnlyImage") or node.get("ascendancyName"):
            return False
        return True

    def _node_type(self, node: dict[str, Any]) -> str:
        if node.get("ascendancyName"):
            return "ascendancy"
        if node.get("isKeystone"):
            return "keystone"
        if node.get("isNotable"):
            return "notable"
        if node.get("isJewelSocket"):
            return "jewel_socket"
        if node.get("classesStart"):
            return "class_start"
        return "small"

    def resolve_start_id(self, start_name: str) -> tuple[str | None, str]:
        """Resolve a class name, ascendancy name, or node name to a main-tree node ID."""
        key = start_name.strip().lower()
        if key in self.class_start_ids:
            return self.class_start_ids[key], f"Class Start ({start_name.title()})"
        if key in self.ascendancy_to_class:
            base_class = self.ascendancy_to_class[key]
            if base_class in self.class_start_ids:
                return (
                    self.class_start_ids[base_class],
                    f"Class Start ({base_class.title()} / {start_name.title()})",
                )
        nid = self.resolve_node_id(start_name, main_tree_only=True)
        if nid:
            return nid, self.nodes[nid].get("name", nid)
        return None, start_name

    def resolve_node_id(
        self, query: str, main_tree_only: bool = True, prefer_near: str | None = None
    ) -> str | None:
        key = query.strip().lower()
        candidates = self._name_to_ids.get(key, [])
        if not candidates:
            # Partial substring match fallback (preferring keystones/notables)
            matches: list[tuple[int, str]] = []
            for name_lower, ids in self._name_to_ids.items():
                if key in name_lower:
                    for nid in ids:
                        node = self.nodes[nid]
                        if main_tree_only and not self._is_traversable_main(nid):
                            continue
                        rank = 0 if node.get("isKeystone") else (1 if node.get("isNotable") else 2)
                        matches.append((rank, nid))
            if not matches:
                return None
            matches.sort(key=lambda x: x[0])
            candidates = [nid for _, nid in matches]

        filtered = [
            nid
            for nid in candidates
            if (not main_tree_only or self._is_traversable_main(nid))
        ]
        if not filtered:
            return None

        if prefer_near and len(filtered) > 1:
            dists = self._distances_from(prefer_near)
            filtered.sort(key=lambda nid: dists.get(nid, 9999))
        return filtered[0]

    def _distances_from(self, start_id: str) -> dict[str, int]:
        if start_id in self._dist_cache:
            return self._dist_cache[start_id]

        dists: dict[str, int] = {start_id: 0}
        queue: deque[str] = deque([start_id])
        while queue:
            curr = queue.popleft()
            next_d = dists[curr] + 1
            for nb in self.nodes[curr].get("neighbors", []):
                if nb not in dists and self._is_traversable_main(nb):
                    dists[nb] = next_d
                    queue.append(nb)

        self._dist_cache[start_id] = dists
        return dists

    def _shortest_path_from_set(
        self, sources: set[str], target_id: str
    ) -> list[str] | None:
        if target_id in sources:
            return [target_id]

        parent: dict[str, str | None] = {s: None for s in sources}
        queue: deque[str] = deque(sources)
        while queue:
            curr = queue.popleft()
            for nb in self.nodes[curr].get("neighbors", []):
                if nb in parent or not self._is_traversable_main(nb):
                    continue
                parent[nb] = curr
                if nb == target_id:
                    path: list[str] = []
                    node: str | None = nb
                    while node is not None:
                        path.append(node)
                        node = parent[node]
                    path.reverse()
                    return path
                queue.append(nb)
        return None

    def search_nodes(
        self,
        query: str | None = None,
        node_type: str = "all",
        class_origin: str | None = None,
        ascendancy: str | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        """Level 1 + 2 search: find Keystones, Notables, Ascendancies, or Small passives with exact stats and point distance."""
        limit = max(1, min(limit, 25))
        tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9%+-]+", query or "") if len(t) >= 2]
        asc_filter = ascendancy.strip().lower() if ascendancy else None

        origin_id: str | None = None
        origin_dists: dict[str, int] = {}
        if class_origin:
            origin_id, _ = self.resolve_start_id(class_origin)
            if origin_id:
                origin_dists = self._distances_from(origin_id)

        scored: list[tuple[int, int, dict[str, Any]]] = []
        for nid, node in self.nodes.items():
            if node.get("isOnlyImage") or node.get("classesStart"):
                continue

            ntype = self._node_type(node)
            node_asc = (node.get("ascendancyName") or "").lower()

            if asc_filter:
                if asc_filter not in node_asc:
                    continue
            elif node_type != "all":
                if node_type == "keystone" and ntype != "keystone":
                    continue
                if node_type == "notable" and ntype != "notable":
                    continue
                if node_type == "ascendancy" and ntype != "ascendancy":
                    continue
                if node_type == "small" and ntype != "small":
                    continue
            else:
                # Default "all": exclude noisy ascendancy smalls unless ascendancy specified
                if ntype == "ascendancy" and not node.get("isNotable") and not node.get("isKeystone"):
                    continue

            name = node.get("name") or ""
            stats = node.get("stats") or []
            if not name and not stats:
                continue

            haystack_name = name.lower()
            haystack_stats = " ".join(stats).lower()
            haystack_all = f"{haystack_name} {haystack_stats}"

            if tokens:
                if not all(tok in haystack_all for tok in tokens):
                    continue
                score = sum(4 for tok in tokens if tok in haystack_name) + sum(
                    2 for tok in tokens if tok in haystack_stats
                )
            else:
                score = 1

            # Boost Keystones & Notables so big build-defining nodes always surface first
            if ntype == "keystone":
                score += 6
            elif ntype == "notable":
                score += 4
            elif ntype == "ascendancy":
                score += 5

            dist = origin_dists.get(nid, 9999) if origin_id else 9999
            entry: dict[str, Any] = {
                "id": nid,
                "name": name,
                "type": ntype,
                "stats": stats,
            }
            if node.get("ascendancyName"):
                entry["ascendancy"] = node["ascendancyName"]
            if origin_id and dist < 9999:
                entry["points_from_start"] = dist
            if node.get("reminderText"):
                entry["reminder"] = node["reminderText"]

            scored.append((-score, dist, entry))

        scored.sort(key=lambda x: (x[0], x[1], x[2]["name"]))
        results = [item[2] for item in scored[:limit]]

        return {
            "tree_version": self.version,
            "query": query,
            "node_type": node_type,
            "class_origin": class_origin,
            "ascendancy": ascendancy,
            "total_matches": len(scored),
            "results": results,
        }

    def plan_path(self, start: str, targets: list[str]) -> dict[str, Any]:
        """Compute exact shortest-path passive point cost and cumulative stats from a class/node to 1-6 targets."""
        start_id, start_label = self.resolve_start_id(start)
        if not start_id:
            return {
                "error": f"Could not resolve starting class or node '{start}'. "
                f"Valid classes: {', '.join(sorted(self.class_start_ids.keys()))}."
            }

        if not targets:
            return {"error": "Provide at least one target Keystone or Notable name."}

        allocated: set[str] = {start_id}
        remaining: list[tuple[str, str]] = []
        not_found: list[str] = []

        for tname in targets[:8]:
            tid = self.resolve_node_id(tname, main_tree_only=True, prefer_near=start_id)
            if not tid:
                not_found.append(tname)
            else:
                remaining.append((tname, tid))

        if not remaining:
            return {
                "error": f"None of the target nodes were found on the main passive tree: {not_found}"
            }

        steps_summary: list[dict[str, Any]] = []
        while remaining:
            best_idx = -1
            best_path: list[str] | None = None
            for idx, (_tname, tid) in enumerate(remaining):
                p = self._shortest_path_from_set(allocated, tid)
                if p is not None and (best_path is None or len(p) < len(best_path)):
                    best_path = p
                    best_idx = idx

            if best_idx == -1 or best_path is None:
                for tname, _ in remaining:
                    not_found.append(f"{tname} (unreachable)")
                break

            tname, tid = remaining.pop(best_idx)
            new_nodes = [nid for nid in best_path if nid not in allocated]
            allocated.update(new_nodes)
            target_node = self.nodes[tid]
            steps_summary.append(
                {
                    "target": target_node.get("name", tname),
                    "type": self._node_type(target_node),
                    "additional_points": len(new_nodes),
                    "stats": target_node.get("stats", []),
                }
            )

        # Exclude the free class start node from passive point count if start is a class start
        start_is_free = bool(self.nodes[start_id].get("classesStart"))
        counted_ids = [nid for nid in allocated if not (start_is_free and nid == start_id)]

        all_stat_lines: list[str] = []
        notables_on_path: list[dict[str, Any]] = []
        jewel_sockets = 0

        for nid in counted_ids:
            node = self.nodes[nid]
            all_stat_lines.extend(node.get("stats") or [])
            ntype = self._node_type(node)
            if ntype in {"keystone", "notable"}:
                notables_on_path.append(
                    {
                        "name": node.get("name"),
                        "type": ntype,
                        "stats": node.get("stats", []),
                    }
                )
            elif ntype == "jewel_socket":
                jewel_sockets += 1

        return {
            "tree_version": self.version,
            "start": start_label,
            "total_passive_points": len(counted_ids),
            "targets_reached": steps_summary,
            "not_found": not_found,
            "notables_and_keystones_on_path": notables_on_path,
            "jewel_sockets_on_path": jewel_sockets,
            "aggregated_stats": _aggregate_stats(all_stat_lines),
        }

    def find_nearby_notables(
        self,
        anchor: str,
        max_distance: int = 6,
        stat_filter: str | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        """Find the closest reachable Keystones and Notables within `max_distance` points of an anchor node or class start."""
        anchor_id, anchor_label = self.resolve_start_id(anchor)
        if not anchor_id:
            return {"error": f"Could not resolve anchor class or node '{anchor}'."}

        max_distance = max(1, min(max_distance, 20))
        limit = max(1, min(limit, 25))
        tokens = [
            t.lower() for t in re.findall(r"[a-zA-Z0-9%+-]+", stat_filter or "") if len(t) >= 2
        ]

        dists = self._distances_from(anchor_id)
        nearby: list[tuple[int, int, dict[str, Any]]] = []

        for nid, dist in dists.items():
            if dist == 0 or dist > max_distance:
                continue
            node = self.nodes[nid]
            ntype = self._node_type(node)
            if ntype not in {"keystone", "notable"}:
                continue
            stats = node.get("stats") or []
            haystack = f"{node.get('name', '').lower()} {' '.join(stats).lower()}"
            if tokens and not all(tok in haystack for tok in tokens):
                continue

            rank = 0 if ntype == "keystone" else 1
            nearby.append(
                (
                    dist,
                    rank,
                    {
                        "name": node.get("name"),
                        "type": ntype,
                        "distance_points": dist,
                        "stats": stats,
                    },
                )
            )

        nearby.sort(key=lambda x: (x[0], x[1], x[2]["name"]))
        return {
            "tree_version": self.version,
            "anchor": anchor_label,
            "max_distance": max_distance,
            "stat_filter": stat_filter,
            "count": len(nearby),
            "nearby_nodes": [item[2] for item in nearby[:limit]],
        }


@lru_cache
def get_passive_tree() -> PassiveTreeEngine:
    return PassiveTreeEngine()
