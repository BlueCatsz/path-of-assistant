"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, Loader2, Minus, Plus } from "lucide-react";
import {
  AttachedBuildElement,
  TreeLayoutData,
  TreeLayoutNode,
  getPassiveTreeLayout,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface PassiveTreeCanvasProps {
  characterClass: string;
  ascendancy: string;
  selectedIds: string[];
  onSelectElement: (el: AttachedBuildElement) => void;
}

let cachedLayout: {
  characterClass: string;
  ascendancy: string;
  lang: string;
  data: TreeLayoutData;
} | null = null;

export default function PassiveTreeCanvas({
  characterClass,
  ascendancy,
  selectedIds,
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
  const [hovered, setHovered] = useState<{
    node: TreeLayoutNode;
    screenX: number;
    screenY: number;
  } | null>(null);

  // Camera transform: world -> screen: sx = (wx - cam.x) * cam.scale + W/2
  const camRef = useRef({ x: 0, y: 0, scale: 0.032 });
  const dragRef = useRef<{ active: boolean; lastX: number; lastY: number; moved: boolean }>({
    active: false,
    lastX: 0,
    lastY: 0,
    moved: false,
  });

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const nodeMap = useMemo(() => {
    const map = new Map<string, TreeLayoutNode>();
    if (layout) {
      for (const n of layout.nodes) map.set(n.id, n);
    }
    return map;
  }, [layout]);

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

    // 1. Draw unselected edges
    ctx.lineWidth = Math.max(0.5, scale * 14);
    ctx.strokeStyle = "rgba(92, 80, 68, 0.28)";
    ctx.beginPath();
    const activeEdges: [TreeLayoutNode, TreeLayoutNode][] = [];
    for (const [aId, bId] of layout.edges) {
      const a = nodeMap.get(aId);
      const b = nodeMap.get(bId);
      if (!a || !b) continue;
      if (selectedSet.has(aId) && selectedSet.has(bId)) {
        activeEdges.push([a, b]);
        continue;
      }
      ctx.moveTo(toScreenX(a.x), toScreenY(a.y));
      ctx.lineTo(toScreenX(b.x), toScreenY(b.y));
    }
    ctx.stroke();

    // 2. Draw highlighted build path edges (glowing gold)
    if (activeEdges.length > 0) {
      ctx.save();
      ctx.shadowColor = "rgba(240, 198, 101, 0.75)";
      ctx.shadowBlur = 8;
      ctx.lineWidth = Math.max(1.8, scale * 32);
      ctx.strokeStyle = "#f0c665";
      ctx.beginPath();
      for (const [a, b] of activeEdges) {
        ctx.moveTo(toScreenX(a.x), toScreenY(a.y));
        ctx.lineTo(toScreenX(b.x), toScreenY(b.y));
      }
      ctx.stroke();
      ctx.restore();
    }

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
      if (sx < -20 || sx > width + 20 || sy < -20 || sy > height + 20) continue;

      const isSel = selectedSet.has(n.id);
      let radius = 1.9;
      if (n.t === "keystone") radius = 5.4;
      else if (n.t === "notable") radius = 3.6;
      else if (n.t === "jewel") radius = 3.8;
      else if (n.t === "start") radius = 5.0;

      const r = Math.max(radius * Math.min(2.2, Math.max(0.85, scale * 28)), 1.5);

      ctx.beginPath();
      ctx.arc(sx, sy, r, 0, Math.PI * 2);

      if (isSel) {
        ctx.fillStyle = n.t === "keystone" ? "#ffdf85" : "#f0c665";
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
  }, [layout, nodeMap, selectedSet]);

  const centerOnBuild = useCallback(() => {
    if (!layout) return;
    if (selectedIds.length > 0) {
      let sx = 0;
      let sy = 0;
      let count = 0;
      for (const id of selectedIds) {
        const n = nodeMap.get(id);
        if (n) {
          sx += n.x;
          sy += n.y;
          count++;
        }
      }
      if (count > 0) {
        camRef.current = { x: sx / count, y: sy / count, scale: 0.048 };
        draw();
        return;
      }
    }
    camRef.current = { x: 0, y: 0, scale: 0.028 };
    draw();
  }, [layout, nodeMap, selectedIds, draw]);

  useEffect(() => {
    if (layout) centerOnBuild();
  }, [layout, selectedIds, centerOnBuild]);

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

  return (
    <div
      ref={containerRef}
      className="relative h-[540px] w-full overflow-hidden rounded-xl border border-[#2c1517] bg-[#040406]"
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
      </div>

      {/* Top-right Legend */}
      <div className="pointer-events-none absolute right-3.5 top-3.5 z-10 rounded-md border border-[#2c1618] bg-[#0d0809]/85 px-2.5 py-1.5 text-[11px] text-[#b8a5a1]">
        {selectedIds.length > 0 ? (
          <span>{t("tree.legend_build", { count: selectedIds.length })}</span>
        ) : (
          <span>{t("tree.legend_empty")}</span>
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
  );
}
