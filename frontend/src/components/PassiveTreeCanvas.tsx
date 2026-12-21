"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Crosshair,
  Loader2,
  Minus,
  Plus,
  ShieldCheck,
  Sparkles,
  Target,
  X,
} from "lucide-react";
import {
  AttachedBuildElement,
  PassiveRespecOption,
  TreeDiffPayload,
  TreeLayoutData,
  TreeLayoutNode,
  analyzePassiveRespec,
  getPassiveTreeLayout,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface PassiveTreeCanvasProps {
  characterClass: string;
  ascendancy: string;
  selectedIds: string[];
  /** Weapon-set-specific nodes keyed by set number ("1", "2", "3"). */
  weaponSetNodes?: Record<string, string[]>;
  /** Active visual Red (remove) / Green (add) diff plan to draw over the tree. */
  treeDiff?: TreeDiffPayload | null;
  onApplyDiff?: (diff: TreeDiffPayload | null) => void;
  sessionId?: string | null;
  onSelectElement: (el: AttachedBuildElement) => void;
}

type SetFilter = "all" | "1" | "2";

let cachedLayout: {
  characterClass: string;
  ascendancy: string;
  lang: string;
  data: TreeLayoutData;
} | null = null;

function formatDeltaPct(v: number): string {
  return `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
}

export default function PassiveTreeCanvas({
  characterClass,
  ascendancy,
  selectedIds,
  weaponSetNodes,
  treeDiff = null,
  onApplyDiff,
  sessionId = null,
  onSelectElement,
}: PassiveTreeCanvasProps) {
  const { lang, t } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const cached =
    cachedLayout?.characterClass === characterClass &&
    cachedLayout.ascendancy === ascendancy &&
    cachedLayout.lang === lang
      ? cachedLayout.data
      : null;
  const [layout, setLayout] = useState<TreeLayoutData | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [setFilter, setSetFilter] = useState<SetFilter>("all");
  const [hovered, setHovered] = useState<{
    node: TreeLayoutNode;
    screenX: number;
    screenY: number;
  } | null>(null);

  // 0-AI-token Respec / Next Points bar state
  const [respecMode, setRespecMode] = useState<"respec" | "next">("respec");
  const [respecPoints, setRespecPoints] = useState<number>(5);
  const [respecWs, setRespecWs] = useState<number>(0);
  const [respecGoal, setRespecGoal] = useState<"no_loss" | "dps" | "ehp">("no_loss");
  const [followGuide, setFollowGuide] = useState<boolean>(true);
  const [analyzing, setAnalyzing] = useState(false);
  // Latest session, so an analysis that finishes after the player switched chats is dropped.
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);
  const [analyzeMessage, setAnalyzeMessage] = useState<string | null>(null);

  // Camera transform: world -> screen: sx = (wx - cam.x) * cam.scale + W/2
  const camRef = useRef({ x: 0, y: 0, scale: 0.032 });
  const dragRef = useRef<{ active: boolean; lastX: number; lastY: number; moved: boolean }>({
    active: false,
    lastX: 0,
    lastY: 0,
    moved: false,
  });

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const ws1Set = useMemo(() => new Set(weaponSetNodes?.["1"] || []), [weaponSetNodes]);
  const ws2Set = useMemo(() => new Set(weaponSetNodes?.["2"] || []), [weaponSetNodes]);
  const hasWeaponSets = ws1Set.size > 0 || ws2Set.size > 0;

  const removeSet = useMemo(() => new Set(treeDiff?.remove_ids || []), [treeDiff]);
  const addStepMap = useMemo(() => {
    const map = new Map<string, number>();
    if (treeDiff?.add_nodes?.length) {
      treeDiff.add_nodes.forEach((n, idx) => map.set(n.id, n.step ?? idx + 1));
    } else if (treeDiff?.add_ids?.length) {
      treeDiff.add_ids.forEach((id, idx) => map.set(id, idx + 1));
    }
    return map;
  }, [treeDiff]);

  const nodeMap = useMemo(() => {
    const map = new Map<string, TreeLayoutNode>();
    if (layout) {
      for (const n of layout.nodes) map.set(n.id, n);
    }
    return map;
  }, [layout]);

  const nodeSetTag = useCallback(
    (id: string): "shared" | "ws1" | "ws2" | null => {
      if (ws1Set.has(id)) return "ws1";
      if (ws2Set.has(id)) return "ws2";
      if (selectedSet.has(id)) return "shared";
      return null;
    },
    [ws1Set, ws2Set, selectedSet]
  );

  const isNodeVisibleForFilter = useCallback(
    (id: string): boolean => {
      if (setFilter === "all") return selectedSet.has(id);
      if (setFilter === "1") return selectedSet.has(id) && !ws2Set.has(id);
      return selectedSet.has(id) && !ws1Set.has(id);
    },
    [setFilter, selectedSet, ws1Set, ws2Set]
  );

  useEffect(() => {
    if (
      cachedLayout?.characterClass === characterClass &&
      cachedLayout.ascendancy === ascendancy &&
      cachedLayout.lang === lang
    ) {
      setLayout(cachedLayout.data);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const data = await getPassiveTreeLayout(characterClass, ascendancy, lang);
        if (cancelled) return;
        cachedLayout = { characterClass, ascendancy, lang, data };
        setLayout(data);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [characterClass, ascendancy, lang]);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas || !layout) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width === 0 || height === 0) return;
    if (canvas.width !== Math.floor(width * dpr) || canvas.height !== Math.floor(height * dpr)) {
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#040406";
    ctx.fillRect(0, 0, width, height);

    const { x: cx, y: cy, scale } = camRef.current;
    const toScreenX = (wx: number) => (wx - cx) * scale + width / 2;
    const toScreenY = (wy: number) => (wy - cy) * scale + height / 2;

    // 1. Draw unselected edges & bucket highlighted edges
    ctx.lineWidth = Math.max(0.5, scale * 14);
    ctx.strokeStyle = "rgba(92, 80, 68, 0.28)";
    ctx.beginPath();
    const sharedEdges: [TreeLayoutNode, TreeLayoutNode][] = [];
    const ws1Edges: [TreeLayoutNode, TreeLayoutNode][] = [];
    const ws2Edges: [TreeLayoutNode, TreeLayoutNode][] = [];
    const removeEdges: [TreeLayoutNode, TreeLayoutNode][] = [];
    const addEdges: [TreeLayoutNode, TreeLayoutNode][] = [];

    for (const [aId, bId] of layout.edges) {
      const a = nodeMap.get(aId);
      const b = nodeMap.get(bId);
      if (!a || !b) continue;

      const aRem = removeSet.has(aId);
      const bRem = removeSet.has(bId);
      const aAdd = addStepMap.has(aId);
      const bAdd = addStepMap.has(bId);
      const aVis = isNodeVisibleForFilter(aId);
      const bVis = isNodeVisibleForFilter(bId);

      if ((aRem && bRem) || (aRem && bVis) || (bRem && aVis)) {
        removeEdges.push([a, b]);
        continue;
      }
      if ((aAdd && bAdd) || (aAdd && bVis) || (bAdd && aVis)) {
        addEdges.push([a, b]);
        continue;
      }
      if (aVis && bVis) {
        if (ws1Set.has(aId) || ws1Set.has(bId)) ws1Edges.push([a, b]);
        else if (ws2Set.has(aId) || ws2Set.has(bId)) ws2Edges.push([a, b]);
        else sharedEdges.push([a, b]);
        continue;
      }
      ctx.moveTo(toScreenX(a.x), toScreenY(a.y));
      ctx.lineTo(toScreenX(b.x), toScreenY(b.y));
    }
    ctx.stroke();

    const strokeEdgeGroup = (
      edges: [TreeLayoutNode, TreeLayoutNode][],
      color: string,
      glow: string,
      lineWidth: number,
      dashed = false
    ) => {
      if (edges.length === 0) return;
      ctx.save();
      ctx.shadowColor = glow;
      ctx.shadowBlur = 8;
      ctx.lineWidth = lineWidth;
      ctx.strokeStyle = color;
      if (dashed) ctx.setLineDash([6, 4]);
      ctx.beginPath();
      for (const [a, b] of edges) {
        ctx.moveTo(toScreenX(a.x), toScreenY(a.y));
        ctx.lineTo(toScreenX(b.x), toScreenY(b.y));
      }
      ctx.stroke();
      ctx.restore();
    };

    strokeEdgeGroup(sharedEdges, "#f0c665", "rgba(240, 198, 101, 0.7)", Math.max(1.8, scale * 32));
    strokeEdgeGroup(ws1Edges, "#38bdf8", "rgba(56, 189, 248, 0.75)", Math.max(1.9, scale * 32));
    strokeEdgeGroup(ws2Edges, "#fb923c", "rgba(251, 146, 60, 0.75)", Math.max(1.9, scale * 32));
    strokeEdgeGroup(removeEdges, "#ef4444", "rgba(239, 68, 68, 0.9)", Math.max(2.4, scale * 40), true);
    strokeEdgeGroup(addEdges, "#22c55e", "rgba(34, 197, 94, 0.9)", Math.max(2.6, scale * 42));

    // 3. Draw center PoE emblem ring
    const centerSx = toScreenX(0);
    const centerSy = toScreenY(0);
    const ringR = Math.max(18, 950 * scale);
    ctx.save();
    ctx.beginPath();
    ctx.arc(centerSx, centerSy, ringR, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(20, 11, 12, 0.9)";
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = "rgba(200, 155, 84, 0.55)";
    ctx.stroke();
    ctx.restore();

    // 4. Draw nodes
    for (const n of layout.nodes) {
      const sx = toScreenX(n.x);
      const sy = toScreenY(n.y);
      if (sx < -24 || sx > width + 24 || sy < -24 || sy > height + 24) continue;

      const isRem = removeSet.has(n.id);
      const addStep = addStepMap.get(n.id);
      const isAdd = addStep !== undefined;
      const isVis = isNodeVisibleForFilter(n.id);
      const tag = nodeSetTag(n.id);

      let radius = 1.9;
      if (n.t === "keystone") radius = 5.4;
      else if (n.t === "notable") radius = 3.6;
      else if (n.t === "jewel") radius = 3.8;
      else if (n.t === "start") radius = 5.0;

      const r = Math.max(radius * Math.min(2.2, Math.max(0.85, scale * 28)), 1.5);

      ctx.beginPath();
      ctx.arc(sx, sy, isRem || isAdd ? r + 2.2 : r, 0, Math.PI * 2);

      if (isRem) {
        ctx.fillStyle = "#ef4444";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = "#fee2e2";
        ctx.stroke();
        if (scale > 0.045) {
          ctx.fillStyle = "#ffffff";
          ctx.font = "bold 11px sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText("−", sx, sy + 0.5);
        }
      } else if (isAdd) {
        ctx.fillStyle = "#22c55e";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = "#dcfce7";
        ctx.stroke();
        if (scale > 0.04) {
          ctx.fillStyle = "#042f14";
          ctx.font = "bold 10px sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(addStep), sx, sy + 0.5);
        }
      } else if (isVis) {
        if (tag === "ws1") {
          ctx.fillStyle = "#38bdf8";
        } else if (tag === "ws2") {
          ctx.fillStyle = "#fb923c";
        } else {
          ctx.fillStyle = n.t === "keystone" ? "#ffdf85" : "#f0c665";
        }
        ctx.fill();
        ctx.lineWidth = 1.2;
        ctx.strokeStyle = "#ffffff";
        ctx.stroke();
      } else if (n.t === "keystone") {
        ctx.fillStyle = "#4d3519";
        ctx.fill();
        ctx.lineWidth = 1;
        ctx.strokeStyle = "#a67e3e";
        ctx.stroke();
      } else if (n.t === "notable") {
        ctx.fillStyle = "#2b241d";
        ctx.fill();
        ctx.lineWidth = 0.8;
        ctx.strokeStyle = "#786349";
        ctx.stroke();
      } else {
        ctx.fillStyle = "rgba(120, 112, 106, 0.45)";
        ctx.fill();
      }
    }
  }, [layout, nodeMap, removeSet, addStepMap, isNodeVisibleForFilter, nodeSetTag, ws1Set, ws2Set]);

  const centerOnIds = useCallback(
    (ids: string[], minScale = 0.048) => {
      if (!layout || ids.length === 0) return false;
      let minX = Infinity;
      let maxX = -Infinity;
      let minY = Infinity;
      let maxY = -Infinity;
      let count = 0;
      for (const id of ids) {
        const n = nodeMap.get(id);
        if (n) {
          if (n.x < minX) minX = n.x;
          if (n.x > maxX) maxX = n.x;
          if (n.y < minY) minY = n.y;
          if (n.y > maxY) maxY = n.y;
          count++;
        }
      }
      if (count === 0) return false;
      const canvas = canvasRef.current;
      const w = canvas?.clientWidth || 720;
      const h = canvas?.clientHeight || 520;
      const spanX = Math.max(800, maxX - minX + 1200);
      const spanY = Math.max(800, maxY - minY + 1200);
      const fitScale = Math.min(0.14, Math.max(minScale, Math.min(w / spanX, h / spanY) * 0.85));
      camRef.current = { x: (minX + maxX) / 2, y: (minY + maxY) / 2, scale: fitScale };
      draw();
      return true;
    },
    [layout, nodeMap, draw]
  );

  const centerOnBuild = useCallback(() => {
    if (!layout) return;
    if (!centerOnIds(selectedIds, 0.048)) {
      camRef.current = { x: 0, y: 0, scale: 0.028 };
      draw();
    }
  }, [layout, selectedIds, centerOnIds, draw]);

  const centerOnDiff = useCallback(() => {
    if (!treeDiff) return;
    const ids = [...(treeDiff.remove_ids || []), ...(treeDiff.add_ids || [])];
    centerOnIds(ids, 0.065);
  }, [treeDiff, centerOnIds]);

  useEffect(() => {
    if (layout) draw();
  }, [layout, setFilter, draw]);

  useEffect(() => {
    if (layout && !treeDiff) centerOnBuild();
  }, [layout, selectedIds, treeDiff, centerOnBuild]);

  useEffect(() => {
    if (layout && treeDiff) centerOnDiff();
  }, [layout, treeDiff, centerOnDiff]);

  useEffect(() => {
    let rafId: number | null = null;
    const scheduleDraw = () => {
      if (rafId != null) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        rafId = null;
        draw();
      });
    };

    window.addEventListener("resize", scheduleDraw);

    const container = containerRef.current;
    let ro: ResizeObserver | null = null;
    if (container && typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(scheduleDraw);
      ro.observe(container);
    }

    return () => {
      window.removeEventListener("resize", scheduleDraw);
      ro?.disconnect();
      if (rafId != null) cancelAnimationFrame(rafId);
    };
  }, [draw]);

  const findNearestNode = (clientX: number, clientY: number): TreeLayoutNode | null => {
    const canvas = canvasRef.current;
    if (!canvas || !layout) return null;
    const rect = canvas.getBoundingClientRect();
    const mx = clientX - rect.left;
    const my = clientY - rect.top;
    const { x: cx, y: cy, scale } = camRef.current;
    const wx = (mx - rect.width / 2) / scale + cx;
    const wy = (my - rect.height / 2) / scale + cy;

    let best: TreeLayoutNode | null = null;
    let bestDistSq = (18 / scale) ** 2;
    for (const n of layout.nodes) {
      const dx = n.x - wx;
      const dy = n.y - wy;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestDistSq) {
        bestDistSq = d2;
        best = n;
      }
    }
    return best;
  };

  const handleWheel = (e: React.WheelEvent) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.18 : 0.85;
    camRef.current.scale = Math.min(0.25, Math.max(0.015, camRef.current.scale * factor));
    draw();
  };

  const handleMouseDown = (e: React.MouseEvent) => {
    dragRef.current = { active: true, lastX: e.clientX, lastY: e.clientY, moved: false };
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (dragRef.current.active) {
      const dx = e.clientX - dragRef.current.lastX;
      const dy = e.clientY - dragRef.current.lastY;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) dragRef.current.moved = true;
      camRef.current.x -= dx / camRef.current.scale;
      camRef.current.y -= dy / camRef.current.scale;
      dragRef.current.lastX = e.clientX;
      dragRef.current.lastY = e.clientY;
      draw();
      return;
    }

    const nearest = findNearestNode(e.clientX, e.clientY);
    if (nearest && nearest.n) {
      const rect = canvasRef.current!.getBoundingClientRect();
      setHovered({
        node: nearest,
        screenX: e.clientX - rect.left,
        screenY: e.clientY - rect.top,
      });
    } else if (hovered) {
      setHovered(null);
    }
  };

  const handleMouseUp = (e: React.MouseEvent) => {
    const wasMoved = dragRef.current.moved;
    dragRef.current.active = false;
    if (!wasMoved) {
      const hit = findNearestNode(e.clientX, e.clientY);
      if (hit && hit.n) {
        onSelectElement({
          kind: "passive",
          name: hit.n,
          subtitle:
            hit.t === "keystone"
              ? "Keystone"
              : hit.t === "notable"
              ? "Notable"
              : "Passive Node",
          data: { id: hit.id, name: hit.n, type: hit.t, stats: hit.s },
        });
      }
    }
  };

  const zoomBy = (factor: number) => {
    camRef.current.scale = Math.min(0.25, Math.max(0.015, camRef.current.scale * factor));
    draw();
  };

  const runRespecAnalysis = async () => {
    if (!sessionId || analyzing) return;
    const requestedFor = sessionId;
    setAnalyzing(true);
    setAnalyzeError(null);
    setAnalyzeMessage(null);
    try {
      const plan = await analyzePassiveRespec(sessionId, {
        mode: respecMode,
        points: respecPoints,
        weapon_set: respecWs,
        goal: respecGoal,
        follow_guide: followGuide,
      });
      if (sessionIdRef.current !== requestedFor) return;
      if (!plan.ok) {
        setAnalyzeError(plan.error || t("tree.analyze_failed"));
        return;
      }
      if (plan.tree_diff) {
        onApplyDiff?.(plan.tree_diff);
        if (respecWs === 1) setSetFilter("1");
        else if (respecWs === 2) setSetFilter("2");
        else setSetFilter("all");
      } else {
        onApplyDiff?.(null);
        setAnalyzeMessage(plan.message || t("tree.no_safe_upgrades"));
      }
    } catch (err) {
      setAnalyzeError(err instanceof Error ? err.message : t("tree.analyze_failed"));
    } finally {
      setAnalyzing(false);
    }
  };

  const selectOption = (opt: PassiveRespecOption) => {
    if (!treeDiff) return;
    onApplyDiff?.({ ...opt, options: treeDiff.options });
  };

  const hoveredTag = hovered ? nodeSetTag(hovered.node.id) : null;
  const hoveredRem = hovered ? removeSet.has(hovered.node.id) : false;
  const hoveredAddStep = hovered ? addStepMap.get(hovered.node.id) : undefined;

  return (
    <div className="space-y-2">
      {/* Compact 0-AI-token Respec / Next Points Control Bar */}
      {sessionId && (
        <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-[#2c1517] bg-[#10090b] px-2.5 py-2 text-[11px]">
          <select
            value={respecMode}
            onChange={(e) => setRespecMode(e.target.value as "respec" | "next")}
            aria-label={t("tree.mode_label")}
            className="rounded border border-[#3a1e20] bg-[#0a0607] px-1.5 py-1 text-[#f3e9dc]"
          >
            <option value="respec">{t("tree.mode_respec")}</option>
            <option value="next">{t("tree.mode_next")}</option>
          </select>
          <select
            value={respecPoints}
            onChange={(e) => setRespecPoints(Number(e.target.value))}
            aria-label={t("tree.points_label")}
            className="rounded border border-[#3a1e20] bg-[#0a0607] px-1.5 py-1 text-[#f3e9dc]"
          >
            {[2, 3, 4, 5, 6, 8].map((n) => (
              <option key={n} value={n}>{t("tree.points", { count: n })}</option>
            ))}
          </select>
          <select
            value={respecWs}
            onChange={(e) => setRespecWs(Number(e.target.value))}
            aria-label={t("tree.ws_label")}
            className="rounded border border-[#3a1e20] bg-[#0a0607] px-1.5 py-1 text-[#f3e9dc]"
          >
            <option value={0}>{t("tree.shared")}</option>
            <option value={1}>{t("tree.set_n", { n: 1 })}</option>
            <option value={2}>{t("tree.set_n", { n: 2 })}</option>
          </select>
          <select
            value={respecGoal}
            onChange={(e) => setRespecGoal(e.target.value as "no_loss" | "dps" | "ehp")}
            aria-label={t("tree.goal_label")}
            className="rounded border border-[#3a1e20] bg-[#0a0607] px-1.5 py-1 text-[#f3e9dc]"
          >
            <option value="no_loss">{t("tree.goal_no_loss")}</option>
            <option value="dps">{t("tree.goal_dps")}</option>
            <option value="ehp">{t("tree.goal_ehp")}</option>
          </select>
          <button
            type="button"
            onClick={() => setFollowGuide((v) => !v)}
            title={t("tree.guardrails_tip")}
            className={`inline-flex items-center gap-1 rounded border px-2 py-1 transition ${
              followGuide
                ? "border-emerald-700/70 bg-emerald-950/40 text-emerald-300"
                : "border-[#3a1e20] bg-[#0a0607] text-[#9c8985]"
            }`}
          >
            <ShieldCheck className="h-3 w-3" />
            {followGuide ? t("tree.guardrails_on") : t("tree.guardrails_off")}
          </button>
          <button
            type="button"
            onClick={() => void runRespecAnalysis()}
            disabled={analyzing}
            className="ml-auto inline-flex items-center gap-1.5 rounded border border-[#b58a42] bg-[#24170c] px-2.5 py-1 font-semibold text-[#f2d291] transition hover:border-[#ebd094] disabled:opacity-50"
          >
            {analyzing ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
            {analyzing ? t("tree.analyzing") : t("tree.analyze")}
          </button>
        </div>
      )}

      {analyzeError && (
        <div className="rounded border border-[#8f2929] bg-[#220c0e] px-2.5 py-1.5 text-[11px] text-[#f3c4c4]">
          {analyzeError}
        </div>
      )}
      {analyzeMessage && (
        <div className="rounded border border-[#5c4527] bg-[#1a120a] px-2.5 py-1.5 text-[11px] text-[#e8d2a2]">
          {analyzeMessage}
        </div>
      )}

      {/* Main Canvas */}
      <div
        ref={containerRef}
        className="relative h-[480px] w-full overflow-hidden rounded-xl border border-[#2c1517] bg-[#040406]"
      >
        {loading && (
          <div className="absolute inset-0 z-10 flex items-center justify-center gap-2 bg-black/70 text-xs text-[#dfba78]">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t("tree.loading")}
          </div>
        )}

        {/* Floating Zoom & Center Controls */}
        <div className="absolute left-3.5 top-3.5 z-10 flex flex-col gap-1.5">
          <button
            onClick={() => zoomBy(1.28)}
            className="flex h-8 w-8 items-center justify-center rounded-md border border-[#3a1e20] bg-[#160d10]/90 text-[#f3e9dc] transition hover:border-[#dfba78]"
            title={t("tree.zoom_in")}
          >
            <Plus className="h-4 w-4" />
          </button>
          <button
            onClick={() => zoomBy(0.78)}
            className="flex h-8 w-8 items-center justify-center rounded-md border border-[#3a1e20] bg-[#160d10]/90 text-[#f3e9dc] transition hover:border-[#dfba78]"
            title={t("tree.zoom_out")}
          >
            <Minus className="h-4 w-4" />
          </button>
          <button
            onClick={centerOnBuild}
            className="flex h-8 w-8 items-center justify-center rounded-md border border-[#3a1e20] bg-[#160d10]/90 text-[#dfba78] transition hover:border-[#dfba78]"
            title={t("tree.center")}
          >
            <Crosshair className="h-4 w-4" />
          </button>
          {treeDiff && (
            <button
              onClick={centerOnDiff}
              className="flex h-8 w-8 items-center justify-center rounded-md border border-emerald-700 bg-emerald-950/90 text-emerald-300 transition hover:border-emerald-400"
              title={t("tree.focus_diff")}
            >
              <Target className="h-4 w-4" />
            </button>
          )}
        </div>

        {/* Top-right Legend + Weapon Set Filter */}
        <div className="absolute right-3.5 top-3.5 z-10 flex flex-col items-end gap-1.5">
          <div className="pointer-events-none flex flex-wrap items-center gap-2 rounded-md border border-[#2c1618] bg-[#0d0809]/90 px-2.5 py-1.5 text-[10.5px] text-[#b8a5a1]">
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#f0c665]" /> {t("tree.shared")}
            </span>
            {hasWeaponSets && (
              <>
                <span className="inline-flex items-center gap-1 text-sky-300">
                  <span className="h-2 w-2 rounded-full bg-[#38bdf8]" /> {t("tree.legend_set_count", { n: 1, count: ws1Set.size })}
                </span>
                <span className="inline-flex items-center gap-1 text-orange-300">
                  <span className="h-2 w-2 rounded-full bg-[#fb923c]" /> {t("tree.legend_set_count", { n: 2, count: ws2Set.size })}
                </span>
              </>
            )}
            {treeDiff && (
              <>
                <span className="inline-flex items-center gap-1 text-red-300">
                  <span className="h-2 w-2 rounded-full bg-[#ef4444]" /> {t("tree.legend_remove", { count: treeDiff.remove_ids.length })}
                </span>
                <span className="inline-flex items-center gap-1 text-emerald-300">
                  <span className="h-2 w-2 rounded-full bg-[#22c55e]" /> {t("tree.legend_add", { count: treeDiff.add_ids.length })}
                </span>
              </>
            )}
          </div>
          <div className="pointer-events-none rounded-md border border-[#2c1618] bg-[#0d0809]/85 px-2.5 py-1 text-[10.5px] text-[#b8a5a1]">
            {selectedIds.length > 0
              ? t("tree.legend_build", { count: selectedIds.length })
              : t("tree.legend_empty")}
          </div>
          {hasWeaponSets && (
            <div className="flex overflow-hidden rounded-md border border-[#2c1618] bg-[#0d0809]/90 text-[10px]">
              {(["all", "1", "2"] as SetFilter[]).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setSetFilter(f)}
                  className={`px-2 py-0.5 transition ${
                    setFilter === f
                      ? "bg-[#2a1c12] font-semibold text-[#f3dca4]"
                      : "text-[#9c8985] hover:text-white"
                  }`}
                >
                  {f === "all" ? t("tree.all_sets") : t("tree.set_n", { n: f })}
                </button>
              ))}
            </div>
          )}
        </div>

        <canvas
          ref={canvasRef}
          onWheel={handleWheel}
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={() => {
            dragRef.current.active = false;
            setHovered(null);
          }}
          className="h-full w-full cursor-grab active:cursor-grabbing"
        />

        {/* Hover Tooltip */}
        {hovered && (
          <div
            style={{
              left: Math.min(hovered.screenX + 14, (containerRef.current?.clientWidth || 600) - 260),
              top: Math.max(12, hovered.screenY - 10),
            }}
            className="pointer-events-none absolute z-20 w-60 rounded-md border border-[#7a5828] bg-[#0e090a]/95 p-2.5 shadow-2xl"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="font-display text-xs font-semibold text-[#f3dca4]">
                  {hovered.node.ln || hovered.node.n}
                </div>
                {hovered.node.ln && (
                  <div className="text-[10px] text-[#9c8985]">({hovered.node.n})</div>
                )}
              </div>
              <span className="shrink-0 rounded bg-[#1e130b] px-1.5 py-0.5 text-[9px] uppercase text-[#e2b66d]">
                {hovered.node.t}
              </span>
            </div>
            {(hoveredRem || hoveredAddStep !== undefined || hoveredTag) && (
              <div className="mt-1 flex flex-wrap gap-1 text-[9.5px] font-semibold">
                {hoveredRem && (
                  <span className="rounded bg-red-950/90 px-1.5 py-0.5 text-red-300">
                    {t("tree.badge_remove")}
                  </span>
                )}
                {hoveredAddStep !== undefined && (
                  <span className="rounded bg-emerald-950/90 px-1.5 py-0.5 text-emerald-300">
                    {t("tree.badge_add", { step: hoveredAddStep })}
                  </span>
                )}
                {hoveredTag === "ws1" && (
                  <span className="rounded bg-sky-950/90 px-1.5 py-0.5 text-sky-300">{t("tree.badge_ws", { n: 1 })}</span>
                )}
                {hoveredTag === "ws2" && (
                  <span className="rounded bg-orange-950/90 px-1.5 py-0.5 text-orange-300">{t("tree.badge_ws", { n: 2 })}</span>
                )}
              </div>
            )}
            {hovered.node.s.length > 0 && (
              <ul className="mt-1.5 space-y-0.5 text-[11px] text-[#dfd8cf]">
                {hovered.node.s.map((st, i) => (
                  <li key={i}>• {st}</li>
                ))}
              </ul>
            )}
            <div className="mt-1.5 text-[10px] text-[#9c8985]">{t("tree.click_attach")}</div>
          </div>
        )}
      </div>

      {/* Active Diff Summary Card */}
      {treeDiff && (
        <div className="space-y-2 rounded-lg border border-[#3a2a1a] bg-[#0f0a0a] p-3 text-[11.5px] text-[#e0d4c8]">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex flex-wrap items-center gap-2 font-semibold text-[#f3dca4]">
                <span>{treeDiff.target_name}</span>
                <span className="rounded bg-[#1f150c] px-1.5 py-0.5 text-[10px] text-[#dfba78]">
                  {treeDiff.weapon_set_label}
                </span>
                {treeDiff.evaluated === false ? (
                  <span className="rounded bg-[#2a1a12] px-1.5 py-0.5 text-[10px] text-amber-300">
                    PoB2 stats unavailable
                  </span>
                ) : (
                  <>
                    <span className="rounded bg-emerald-950/70 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                      DPS {formatDeltaPct(treeDiff.dps_pct)}
                    </span>
                    <span className="rounded bg-sky-950/70 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                      EHP {formatDeltaPct(treeDiff.ehp_pct)}
                    </span>
                  </>
                )}
                <span className="text-[10px] text-[#a5928c]">
                  {t("tree.net_points", { points: treeDiff.net_points >= 0 ? `+${treeDiff.net_points}` : treeDiff.net_points })}
                </span>
              </div>
              {treeDiff.evaluated !== false && (
              <div className="mt-0.5 text-[10.5px] text-[#a89690] tabular-nums">
                DPS {Math.round(treeDiff.before.dps).toLocaleString()} → {Math.round(treeDiff.after.dps).toLocaleString()} ·
                EHP {Math.round(treeDiff.before.ehp).toLocaleString()} → {Math.round(treeDiff.after.ehp).toLocaleString()} ·
                Spirit {treeDiff.before.spirit_unreserved} → {treeDiff.after.spirit_unreserved} ·
                Res {treeDiff.after.fire_res}/{treeDiff.after.cold_res}/{treeDiff.after.lightning_res} (Chaos {treeDiff.after.chaos_res})
              </div>
              )}
              {treeDiff.warnings && treeDiff.warnings.length > 0 && (
                <ul className="mt-1 space-y-0.5 text-[10.5px] text-amber-300">
                  {treeDiff.warnings.map((w, i) => (
                    <li key={i}>⚠ {w}</li>
                  ))}
                </ul>
              )}
              {treeDiff.unresolved && treeDiff.unresolved.length > 0 && (
                <div className="mt-1 text-[10.5px] text-[#c9a3a0]">
                  {t("tree.not_found", { names: treeDiff.unresolved.join(", ") })}
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={() => onApplyDiff?.(null)}
              className="rounded p-1 text-[#9c8985] hover:bg-[#1e1213] hover:text-white"
              title={t("tree.clear_diff")}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {treeDiff.options && treeDiff.options.length > 1 && (
            <div className="flex flex-wrap gap-1">
              {treeDiff.options.map((opt, idx) => {
                const active = opt.target_id === treeDiff.target_id && opt.remove_ids.join(",") === treeDiff.remove_ids.join(",");
                return (
                  <button
                    key={`${opt.target_id}-${idx}`}
                    type="button"
                    onClick={() => selectOption(opt)}
                    className={`rounded border px-2 py-0.5 text-[10px] transition ${
                      active
                        ? "border-[#dfba78] bg-[#24170c] font-semibold text-[#f3dca4]"
                        : "border-[#321a1c] bg-[#140b0c] text-[#a89690] hover:text-white"
                    }`}
                  >
                    #{idx + 1} {opt.target_name} ({formatDeltaPct(opt.dps_pct)} / {formatDeltaPct(opt.ehp_pct)})
                  </button>
                );
              })}
            </div>
          )}

          <div className="grid gap-2 sm:grid-cols-2">
            {treeDiff.remove_nodes.length > 0 && (
              <div className="rounded border border-red-900/50 bg-red-950/20 p-2">
                <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-red-300">
                  {t("tree.remove_refund", { count: treeDiff.remove_nodes.length })}
                </div>
                <ul className="space-y-0.5 text-[10.5px] text-red-100">
                  {treeDiff.remove_nodes.map((n, i) => (
                    <li key={`${n.id}-${i}`} className="flex items-center justify-between gap-2">
                      <span className="truncate">− {n.name}</span>
                      <span className="shrink-0 text-[9.5px] text-red-300/80">{n.alloc_mode_label}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div className={`rounded border border-emerald-900/50 bg-emerald-950/20 p-2 ${treeDiff.remove_nodes.length === 0 ? "sm:col-span-2" : ""}`}>
              <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-emerald-300">
                {t("tree.add_in_order", { count: treeDiff.add_nodes.length })}
              </div>
              <ul className="space-y-0.5 text-[10.5px] text-emerald-100">
                {treeDiff.add_nodes.map((n, i) => (
                  <li key={`${n.id}-${i}`} className="flex items-center justify-between gap-2">
                    <span className="truncate">{n.step ?? i + 1}. {n.name}</span>
                    <span className="shrink-0 text-[9.5px] text-emerald-300/80">{n.alloc_mode_label}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
