"""Deterministic PoB2 passive tree respec & next-points optimizer service.

Wraps the headless LuaJIT ``poa_passive_respec`` evaluator with:
- Guide guardrail alignment (locks guide keystones/notables & prioritizes missing targets when enabled)
- Human-readable Weapon Set labels (Shared / Weapon Set 1 / Weapon Set 2)
- Exact node stats from the local PoE 2 passive tree JSON
- Compact ``tree_diff`` payload shared by both the chat SSE stream and the in-app Red/Green canvas
- Lightweight intent detection for chat questions about respeccing or spending next passive points
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.passive_tree import get_passive_tree
from app.pob_engine import pob_engine

_ALLOC_MODE_LABELS = {
    0: "Shared",
    1: "Weapon Set 1",
    2: "Weapon Set 2",
}

_RESPEC_WORDS_RE = re.compile(
    r"\b(respec|re-?spec|reallocate|refund|unspec|swap\s+(?:my\s+)?passives?|rework\s+(?:my\s+)?tree|"
    r"optimize\s+(?:my\s+)?(?:passive\s+)?tree|fix\s+(?:my\s+)?(?:passive\s+)?tree|"
    r"change\s+(?:my\s+)?(?:passive\s+)?tree)\b",
    re.I,
)
_NEXT_POINTS_RE = re.compile(
    r"\b(next\s+(?:few|couple(?:\s+of)?|\d+)\s+(?:passive\s+)?points?|"
    r"where\s+(?:should|do)\s+i\s+put\s+(?:my\s+)?(?:next\s+)?(?:\d+\s+|few\s+|couple(?:\s+of)?\s+)?points?|"
    r"what\s+should\s+i\s+(?:put\s+my\s+points|spec|level)\s+into|"
    r"spend\s+(?:my\s+)?(?:next\s+)?(?:\d+\s+)?(?:passive\s+)?points?)\b",
    re.I,
)
_POINT_COUNT_RE = re.compile(r"\b(\d{1,2})\s*(?:passive\s+)?(?:points?|pts?)\b", re.I)
_WS_RE = re.compile(r"\bweapon\s*set\s*(1|2)\b", re.I)
_IGNORE_GUIDE_RE = re.compile(
    r"\b(ignore\s+(?:the\s+)?guide|without\s+(?:the\s+)?guide|no\s+guardrails?|free\s+optimi[sz]e|off[- ]guide)\b",
    re.I,
)
_GOAL_DPS_RE = re.compile(r"\b(max\s+dps|more\s+dps|dps\s+focus|pure\s+dps|more\s+damage)\b", re.I)
_GOAL_EHP_RE = re.compile(r"\b(max\s+ehp|tankier|more\s+ehp|survivability|defence\s+focus|defense\s+focus)\b", re.I)


def detect_respec_intent(user_text: str) -> dict[str, Any] | None:
    """Detect whether a chat message asks for passive respec or next-point recommendations."""
    text = (user_text or "").strip()
    if not text or len(text) > 1200:
        return None
    is_respec = bool(_RESPEC_WORDS_RE.search(text))
    is_next = bool(_NEXT_POINTS_RE.search(text))
    if not is_respec and not is_next:
        return None

    mode = "respec" if is_respec else "next"
    points = 5 if mode == "respec" else 4
    m_pts = _POINT_COUNT_RE.search(text)
    if m_pts:
        points = max(1, min(12, int(m_pts.group(1))))

    weapon_set = 0
    m_ws = _WS_RE.search(text)
    if m_ws:
        weapon_set = int(m_ws.group(1))

    goal = "no_loss"
    if _GOAL_DPS_RE.search(text):
        goal = "dps"
    elif _GOAL_EHP_RE.search(text):
        goal = "ehp"

    follow_guide = not bool(_IGNORE_GUIDE_RE.search(text))
    return {
        "mode": mode,
        "points": points,
        "weapon_set": weapon_set,
        "goal": goal,
        "follow_guide": follow_guide,
    }


def _extract_guide_constraints(
    loaded_build: dict[str, Any] | None,
    guide: dict[str, Any] | None,
) -> tuple[list[str], list[str]]:
    """Collect locked (allocated) and preferred (unallocated) node IDs from build/guide metadata.

    Note: PoE 2 `.build` JSON guides carry gear & skills (not passive IDs), while imported
    Mobalytics HTML builds carry full passive node lists on `loaded_build`.
    """
    locked: list[str] = []
    preferred: list[str] = []
    passives = (loaded_build or {}).get("passives") if isinstance(loaded_build, dict) else None
    if not isinstance(passives, dict):
        variants = (loaded_build or {}).get("variants") if isinstance(loaded_build, dict) else None
        if isinstance(variants, list) and variants and isinstance(variants[0], dict):
            passives = variants[0].get("passives") if isinstance(variants[0].get("passives"), dict) else None
    allocated_set = {str(n) for n in ((passives or {}).get("selected_ids") or [])}

    # If a guide payload ever carries explicit passive IDs (e.g. Mobalytics variant/stage), honor them.
    if isinstance(guide, dict):
        raw_guide_ids: list[str] = []
        stages = guide.get("stages") or []
        stage_idx = min(int(guide.get("stage") or 0), len(stages) - 1) if stages else -1
        if stage_idx >= 0 and isinstance(stages[stage_idx], dict):
            gp = stages[stage_idx].get("passives") or {}
            if isinstance(gp, dict):
                raw_guide_ids.extend(str(n) for n in (gp.get("selected_ids") or []))
            elif isinstance(gp, list):
                raw_guide_ids.extend(str(n) for n in gp)
        for nid in raw_guide_ids:
            if not nid.isdigit():
                continue
            if nid in allocated_set:
                locked.append(nid)
            else:
                preferred.append(nid)

    return sorted(set(locked)), sorted(set(preferred))


def _enrich_nodes(nodes: list[dict[str, Any]], tree_nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for node in nodes or []:
        nid = str(node.get("id") or "")
        meta = tree_nodes.get(nid) or {}
        mode_num = int(node.get("alloc_mode") or 0)
        enriched.append(
            {
                "id": nid,
                "name": str(node.get("name") or meta.get("name") or nid),
                "type": str(node.get("type") or "Normal"),
                "alloc_mode": mode_num,
                "alloc_mode_label": _ALLOC_MODE_LABELS.get(mode_num, f"Weapon Set {mode_num}"),
                "stats": [str(s) for s in (meta.get("stats") or [])],
                **({"step": int(node["step"])} if "step" in node else {}),
            }
        )
    return enriched


def _compact_stats(stats: dict[str, Any] | None, dps_stat: str) -> dict[str, Any]:
    s = stats or {}
    return {
        "dps_stat": dps_stat,
        "dps": round(float(s.get(dps_stat) or 0), 1),
        "ehp": round(float(s.get("TotalEHP") or 0), 1),
        "life": round(float(s.get("Life") or 0)),
        "energy_shield": round(float(s.get("EnergyShield") or 0)),
        "spirit": round(float(s.get("Spirit") or 0)),
        "spirit_unreserved": round(float(s.get("SpiritUnreserved") or 0)),
        "fire_res": round(float(s.get("FireResist") or 0)),
        "cold_res": round(float(s.get("ColdResist") or 0)),
        "lightning_res": round(float(s.get("LightningResist") or 0)),
        "chaos_res": round(float(s.get("ChaosResist") or 0)),
        "str": round(float(s.get("Str") or 0)),
        "dex": round(float(s.get("Dex") or 0)),
        "int": round(float(s.get("Int") or 0)),
    }


def _build_option(
    raw: dict[str, Any],
    *,
    mode: str,
    goal: str,
    follow_guide: bool,
    dps_stat: str,
    tree_nodes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    rem = _enrich_nodes(raw.get("remove_nodes") or [], tree_nodes)
    add = _enrich_nodes(raw.get("add_nodes") or [], tree_nodes)
    ws = int(raw.get("weapon_set") or 0)
    ws_label = _ALLOC_MODE_LABELS.get(ws, f"Weapon Set {ws}")
    dps_pct = float(raw.get("dps_pct") or 0.0)
    ehp_pct = float(raw.get("ehp_pct") or 0.0)
    pts_rem = int(raw.get("points_refunded") or len(rem))
    pts_add = int(raw.get("points_added") or len(add))
    if mode == "next":
        summary = f"Add {raw.get('target_name')} ({pts_add} pt, {ws_label}): DPS {dps_pct:+.1f}% · EHP {ehp_pct:+.1f}%"
    else:
        summary = (
            f"Swap {pts_rem} pt → {raw.get('target_name')} ({pts_add} pt, {ws_label}): "
            f"DPS {dps_pct:+.1f}% · EHP {ehp_pct:+.1f}%"
        )
    return {
        "target_id": str(raw.get("target_id") or ""),
        "target_name": str(raw.get("target_name") or ""),
        "target_type": str(raw.get("target_type") or "Notable"),
        "guide_aligned": bool(raw.get("guide_aligned")),
        "mode": mode,
        "goal": goal,
        "follow_guide": follow_guide,
        "weapon_set": ws,
        "weapon_set_label": ws_label,
        "points_refunded": pts_rem,
        "points_added": pts_add,
        "net_points": int(raw.get("net_points") or (pts_add - pts_rem)),
        "dps_pct": round(dps_pct, 2),
        "ehp_pct": round(ehp_pct, 2),
        "score": float(raw.get("score") or 0.0),
        "remove_ids": [n["id"] for n in rem],
        "add_ids": [n["id"] for n in add],
        "remove_nodes": rem,
        "add_nodes": add,
        "before": _compact_stats(raw.get("before"), dps_stat),
        "after": _compact_stats(raw.get("after"), dps_stat),
        "summary": summary,
    }


def analyze_passive_respec(
    build_xml: str,
    *,
    mode: str = "respec",
    points: int = 5,
    weapon_set: int = 0,
    goal: str = "no_loss",
    follow_guide: bool = True,
    loaded_build: dict[str, Any] | None = None,
    guide: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run headless PoB2 passive tree analysis and return ranked visual diff options."""
    if not build_xml:
        return {"ok": False, "error": "No PoB2 build XML is loaded for this session."}
    safe_mode = "next" if mode == "next" else "respec"
    safe_points = max(1, min(12, int(points)))
    safe_ws = weapon_set if weapon_set in (1, 2) else 0
    safe_goal = goal if goal in ("no_loss", "dps", "ehp") else "no_loss"

    locked_ids: list[str] = []
    preferred_ids: list[str] = []
    if follow_guide:
        locked_ids, preferred_ids = _extract_guide_constraints(loaded_build, guide)

    raw = pob_engine.passive_respec(
        build_xml,
        mode=safe_mode,
        points=safe_points,
        weapon_set=safe_ws,
        goal=safe_goal,
        locked_ids=locked_ids,
        preferred_ids=preferred_ids,
        lock_keystones=follow_guide,
    )
    if not raw or not raw.get("ok"):
        return {
            "ok": False,
            "error": (raw or {}).get("error") or "PoB2 could not evaluate passive tree changes.",
        }

    tree_nodes: dict[str, dict[str, Any]] = {}
    try:
        tree_nodes = _tree_for_build(loaded_build).nodes
    except Exception:
        tree_nodes = {}

    dps_stat = str(raw.get("dps_stat") or "CombinedDPS")
    options = [
        _build_option(
            rec,
            mode=safe_mode,
            goal=safe_goal,
            follow_guide=follow_guide,
            dps_stat=dps_stat,
            tree_nodes=tree_nodes,
        )
        for rec in (raw.get("recommendations") or [])
        if isinstance(rec, dict)
    ]

    top = options[0] if options else None
    tree_diff = (
        {
            **top,
            "options": options,
        }
        if top
        else None
    )
    return {
        "ok": True,
        "mode": safe_mode,
        "points": safe_points,
        "weapon_set": safe_ws,
        "weapon_set_label": _ALLOC_MODE_LABELS.get(safe_ws, "Shared"),
        "calc_weapon_set": int(raw.get("calc_weapon_set") or 1),
        "goal": safe_goal,
        "follow_guide": follow_guide,
        "dps_stat": dps_stat,
        "base": _compact_stats(raw.get("base"), dps_stat),
        "evaluated_branches": int(raw.get("evaluated_branches") or 0),
        "evaluated_targets": int(raw.get("evaluated_targets") or 0),
        "evaluated_swaps": int(raw.get("evaluated_swaps") or 0),
        "recommendations": options,
        "tree_diff": tree_diff,
        "message": (
            None
            if options
            else f"No connected {safe_goal.replace('_', '-')} {'upgrade' if safe_mode == 'next' else 'respec'} found within {safe_points} point(s) without lowering stats/caps. Try increasing points or switching goal to DPS/EHP."
        ),
    }


def format_respec_for_prompt(plan: dict[str, Any]) -> str:
    """Compact deterministic PoB2 passive respec block injected into the LLM prompt."""
    recs = plan.get("recommendations") or []
    lines = [
        "### Deterministic PoB2 Passive Tree Respec Plan (UI visual Red/Green diff button is ALREADY attached)",
        f"- Mode: `{plan['mode']}` | Budget: `{plan['points']}` pts | Target set: `{plan['weapon_set_label']}` (calculated on Weapon Set `{plan['calc_weapon_set']}`) | Goal: `{plan['goal']}` | Follow guide: `{plan['follow_guide']}`",
    ]
    if not recs:
        lines.append(f"- Result: {plan.get('message') or 'No qualifying swaps found.'}")
        return "\n".join(lines)

    for idx, opt in enumerate(recs[:3], 1):
        rem_text = ", ".join(
            f"{n['name']} [{n['alloc_mode_label']}]" for n in opt["remove_nodes"]
        ) or "None"
        add_text = " → ".join(
            f"{n['step']}. {n['name']} [{n['alloc_mode_label']}]" for n in opt["add_nodes"]
        )
        b, a = opt["before"], opt["after"]
        lines.append(
            f"- **Option #{idx} — {opt['target_name']}** "
            f"(DPS {b['dps']:,.0f} → {a['dps']:,.0f} [{opt['dps_pct']:+.2f}%], "
            f"EHP {b['ehp']:,.0f} → {a['ehp']:,.0f} [{opt['ehp_pct']:+.2f}%], "
            f"net {opt['net_points']:+d} pt)"
        )
        if opt["remove_nodes"]:
            lines.append(f"  - Remove (RED): {rem_text}")
        lines.append(f"  - Add (GREEN): {add_text}")
    lines.append(
        "- Note: Tell the player to click **Show Respec on Tree** below this reply to inspect the Red (remove) / Green (add) / Weapon Set diagram in the Passive Tree tab."
    )
    return "\n".join(lines)


_TREE_DIFF_BLOCK_RE = re.compile(r"```tree_diff\s*(\{.*?\})\s*```", re.I | re.S)


def extract_tree_diff_directive(text: str) -> tuple[str, dict[str, Any] | None]:
    """Extract and remove a fenced `` ```tree_diff `` JSON directive from an assistant reply."""
    raw = text or ""
    matches = list(_TREE_DIFF_BLOCK_RE.finditer(raw))
    if not matches:
        return raw, None
    parsed: dict[str, Any] | None = None
    for m in reversed(matches):
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                parsed = obj
                break
        except ValueError:
            continue
    if parsed is None:
        return raw, None
    cleaned = _TREE_DIFF_BLOCK_RE.sub("", raw).strip()
    return cleaned, parsed


def _tree_for_build(loaded_build: dict[str, Any] | None) -> Any:
    """The passive tree as this character sees it (class/ascendancy switchable nodes resolved)."""
    tree = get_passive_tree()
    if not isinstance(loaded_build, dict):
        return tree
    return tree.for_character(
        str(loaded_build.get("class_name") or ""),
        str(loaded_build.get("ascendancy") or ""),
    )


def _get_passives_dict(loaded_build: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(loaded_build, dict):
        return {}
    if isinstance(loaded_build.get("passives"), dict):
        return loaded_build["passives"]
    variants = loaded_build.get("variants")
    if isinstance(variants, list) and variants and isinstance(variants[0], dict):
        p = variants[0].get("passives")
        if isinstance(p, dict):
            return p
    return {}


# PoB2-style node type labels, so custom diffs match what ``poa_passive_respec`` returns.
_TREE_TYPE_LABELS = {
    "keystone": "Keystone",
    "notable": "Notable",
    "small": "Normal",
    "jewel_socket": "Socket",
    "ascendancy": "Ascendancy",
    "class_start": "ClassStart",
}
_MIN_PARTIAL_NAME_LEN = 3


def _class_start_id(tree: Any, loaded_build: dict[str, Any] | None) -> str | None:
    if not isinstance(loaded_build, dict):
        return None
    for key in ("class_name", "ascendancy"):
        name = str(loaded_build.get(key) or "").strip().lower()
        if not name:
            continue
        cls = tree.ascendancy_to_class.get(name, name)
        start = tree.class_start_ids.get(cls)
        if start:
            return str(start)
    return None


def _unreached_from_start(tree: Any, start_id: str, node_ids: set[str]) -> set[str]:
    """Main-tree nodes in ``node_ids`` that are no longer connected to the class start."""
    main = {nid for nid in node_ids if tree._is_traversable_main(nid)}
    seen = {start_id}
    stack = [start_id]
    while stack:
        cur = stack.pop()
        for nb in (tree.nodes.get(cur) or {}).get("neighbors") or []:
            nb = str(nb)
            if nb in main and nb not in seen:
                seen.add(nb)
                stack.append(nb)
    return main - seen


def _orphaned_after_change(
    tree: Any,
    loaded_build: dict[str, Any] | None,
    allocated: set[str],
    kept: set[str],
) -> list[str]:
    """Nodes a removal would disconnect from the class start (empty when that can't be judged)."""
    start = _class_start_id(tree, loaded_build)
    if not start or start not in tree.nodes:
        return []
    # If the stored tree isn't fully traceable before the change (older tree data, unknown ids),
    # don't guess: a false "orphaned" warning is worse than none.
    if _unreached_from_start(tree, start, allocated):
        return []
    return sorted(_unreached_from_start(tree, start, kept))


def build_custom_tree_diff(
    directive: dict[str, Any],
    *,
    loaded_build: dict[str, Any] | None,
    build_xml: str | None = None,
) -> dict[str, Any] | None:
    """Resolve an arbitrary AI-recommended passive diff onto the real tree with PoB2 math."""
    tree = _tree_for_build(loaded_build)
    tree_nodes = tree.nodes
    passives = _get_passives_dict(loaded_build)
    allocated_ids = [str(n) for n in (passives.get("selected_ids") or []) if str(n).isdigit()]
    allocated_set = set(allocated_ids)

    ws_map = passives.get("weapon_set_nodes") if isinstance(passives.get("weapon_set_nodes"), dict) else {}
    ws1_set = {str(n) for n in (ws_map.get("1") or [])}
    ws2_set = {str(n) for n in (ws_map.get("2") or [])}

    def alloc_mode_of(nid: str) -> int:
        if nid in ws1_set:
            return 1
        if nid in ws2_set:
            return 2
        return 0

    try:
        req_ws = int(directive.get("weapon_set") or 0)
    except (TypeError, ValueError):
        req_ws = 0
    if req_ws not in (0, 1, 2):
        req_ws = 0

    raw_remove = directive.get("remove") or directive.get("remove_nodes") or []
    raw_add = directive.get("add") or directive.get("add_nodes") or []
    if not isinstance(raw_remove, list):
        raw_remove = []
    if not isinstance(raw_add, list):
        raw_add = []

    # Resolve removals against actually allocated nodes (supports duplicate names like "Projectile Speed").
    remove_ids: list[str] = []
    used_rem: set[str] = set()
    unresolved: list[str] = []
    warnings: list[str] = []
    for entry in raw_remove:
        token = str(entry.get("id") or entry.get("name") or "") if isinstance(entry, dict) else str(entry or "")
        token = token.strip()
        if not token:
            continue
        if token.isdigit() and token in allocated_set and token not in used_rem:
            remove_ids.append(token)
            used_rem.add(token)
            continue
        low = token.lower()
        exact = [nid for nid in allocated_ids if nid not in used_rem and (tree_nodes.get(nid, {}).get("name") or "").strip().lower() == low]
        # Partial matches only for meaningful tokens: "a" or "of" would otherwise hit any node.
        cands = exact or (
            [nid for nid in allocated_ids if nid not in used_rem and low in (tree_nodes.get(nid, {}).get("name") or "").strip().lower()]
            if len(low) >= _MIN_PARTIAL_NAME_LEN
            else []
        )
        if not cands:
            unresolved.append(token)
        if cands:
            if req_ws in (1, 2):
                cands.sort(key=lambda nid: (alloc_mode_of(nid) != req_ws, nid))
            pick = cands[0]
            remove_ids.append(pick)
            used_rem.add(pick)

    # Resolve additions with automatic shortest-path travel routing from remaining allocated tree.
    remaining_allocated = allocated_set - set(remove_ids)
    anchor_set = remaining_allocated if remaining_allocated else allocated_set
    add_tokens: list[str] = []
    for entry in raw_add:
        token = str(entry.get("id") or entry.get("name") or "") if isinstance(entry, dict) else str(entry or "")
        token = token.strip()
        if token:
            add_tokens.append(token)

    add_ids: list[str] = []
    if add_tokens and anchor_set:
        routed = tree.plan_from_allocated(anchor_set, add_tokens)
        unresolved.extend(str(t) for t in (routed.get("not_found") or []))
        if routed.get("error") and not routed.get("path"):
            unresolved.extend(t for t in add_tokens if t not in unresolved)
        for step_entry in routed.get("path") or []:
            nid = str(step_entry.get("id") or "")
            if not nid or nid in add_ids:
                continue
            if nid in remove_ids:
                # The shortest route to a new target runs through a node the plan removes: removing
                # it would leave the new nodes disconnected, so keep it instead of re-buying it.
                remove_ids.remove(nid)
                warnings.append(
                    f"Kept {(tree_nodes.get(nid) or {}).get('name') or nid}: the path to the new nodes runs through it."
                )
                continue
            if nid not in allocated_set:
                add_ids.append(nid)
    elif add_tokens:
        for tok in add_tokens:
            nid = tok if tok.isdigit() and tok in tree_nodes else tree.resolve_node_id(tok, main_tree_only=True)
            if not nid:
                unresolved.append(tok)
            elif nid not in add_ids:
                add_ids.append(nid)

    orphaned = (
        _orphaned_after_change(tree, loaded_build, allocated_set, (allocated_set - set(remove_ids)) | set(add_ids))
        if remove_ids
        else []
    )
    if orphaned:
        names = ", ".join(str((tree_nodes.get(n) or {}).get("name") or n) for n in orphaned[:6])
        more = f" (+{len(orphaned) - 6} more)" if len(orphaned) > 6 else ""
        warnings.append(
            f"Removing these nodes disconnects {len(orphaned)} allocated node(s) from your class start: {names}{more}. "
            "PoB2 won't count them until the path is reconnected."
        )

    if not remove_ids and not add_ids:
        return None

    remove_nodes = [
        {
            "id": nid,
            "name": str((tree_nodes.get(nid) or {}).get("name") or nid),
            "type": _TREE_TYPE_LABELS.get(tree._node_type(tree_nodes[nid]), "Normal") if nid in tree_nodes else "Normal",
            "alloc_mode": alloc_mode_of(nid),
            "alloc_mode_label": _ALLOC_MODE_LABELS.get(alloc_mode_of(nid), "Shared"),
            "stats": [str(s) for s in ((tree_nodes.get(nid) or {}).get("stats") or [])],
        }
        for nid in remove_ids
    ]
    add_nodes = [
        {
            "id": nid,
            "name": str((tree_nodes.get(nid) or {}).get("name") or nid),
            "type": _TREE_TYPE_LABELS.get(tree._node_type(tree_nodes[nid]), "Normal") if nid in tree_nodes else "Normal",
            "alloc_mode": req_ws,
            "alloc_mode_label": _ALLOC_MODE_LABELS.get(req_ws, "Shared"),
            "stats": [str(s) for s in ((tree_nodes.get(nid) or {}).get("stats") or [])],
            "step": idx,
        }
        for idx, nid in enumerate(add_ids, 1)
    ]

    eval_res: dict[str, Any] | None = None
    if build_xml and pob_engine.available():
        eval_res = pob_engine.passive_eval(
            build_xml,
            add_ids=add_ids,
            remove_ids=remove_ids,
            weapon_set=req_ws,
        )

    dps_stat = str((eval_res or {}).get("dps_stat") or "CombinedDPS")
    before = _compact_stats((eval_res or {}).get("before"), dps_stat)
    after = _compact_stats((eval_res or {}).get("after"), dps_stat)
    dps_pct = round(float((eval_res or {}).get("dps_pct") or 0.0), 2)
    ehp_pct = round(float((eval_res or {}).get("ehp_pct") or 0.0), 2)

    ws_label = _ALLOC_MODE_LABELS.get(req_ws, "Shared")
    target_names = [n["name"] for n in add_nodes if n["type"] in ("Keystone", "Notable")]
    title = str(directive.get("summary") or "").strip() or (
        " → ".join(target_names[:3]) if target_names else "Custom Passive Plan"
    )
    mode = "respec" if remove_ids else "next"
    pts_rem = len(remove_ids)
    pts_add = len(add_ids)
    evaluated = bool(eval_res and eval_res.get("ok", True) and eval_res.get("after"))
    stats_text = f"DPS {dps_pct:+.1f}% · EHP {ehp_pct:+.1f}%" if evaluated else "PoB2 stats unavailable"

    return {
        "target_id": add_ids[-1] if add_ids else remove_ids[0],
        "target_name": title,
        "target_type": "Custom",
        "guide_aligned": False,
        "mode": mode,
        "goal": "no_loss",
        "follow_guide": True,
        "weapon_set": req_ws,
        "weapon_set_label": ws_label,
        "points_refunded": pts_rem,
        "points_added": pts_add,
        "net_points": pts_add - pts_rem,
        "dps_pct": dps_pct,
        "ehp_pct": ehp_pct,
        "score": round(dps_pct + ehp_pct, 2),
        "remove_ids": remove_ids,
        "add_ids": add_ids,
        "remove_nodes": remove_nodes,
        "add_nodes": add_nodes,
        "before": before,
        "after": after,
        "summary": f"{title} ({pts_rem} rem / {pts_add} add, {ws_label}): {stats_text}",
        "evaluated": evaluated,
        "unresolved": list(dict.fromkeys(unresolved)),
        "orphaned_ids": orphaned,
        "warnings": warnings,
        "options": [],
    }
