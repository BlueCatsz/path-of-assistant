"use client";

import { useState } from "react";
import type { ProgressPoint } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { type Metric, useProgressTexts } from "@/lib/useProgressTexts";

const WIDTH = 620;
const HEIGHT = 210;
const PLOT = { left: 52, right: WIDTH - 14, top: 12, bottom: HEIGHT - 24 };
const LINE = "#dfba78";
const SURFACE = "#090607";

/** About three round values from low to high, for the axis. */
function ticks(low: number, high: number): number[] {
  const rough = Math.max(high - low, 1) / 3;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max([1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? 1, 1);
  const first = Math.floor(low / step) * step;
  if (high === low) return [first - step, first, first + step];
  return Array.from({ length: Math.ceil((high - first) / step) + 1 }, (_, n) => first + n * step);
}

/** The points that have a number for this metric, oldest first. */
export function pointsOf(points: ProgressPoint[], metric: Metric): { p: ProgressPoint; value: number }[] {
  return points.flatMap((p) => (p[metric] === null ? [] : [{ p, value: p[metric] as number }]));
}

interface ProgressChartProps {
  points: ProgressPoint[];
  metric: Metric;
}

/** One metric over time. A hollow point: something else than the gear or tree changed there too. */
export default function ProgressChart({ points, metric }: ProgressChartProps) {
  const { t } = useI18n();
  const { names, show, when, changes } = useProgressTexts();
  const [hovered, setHovered] = useState<number | null>(null);
  const line = pointsOf(points, metric);
  const values = line.map((d) => d.value);
  const axis = line.length ? ticks(Math.min(...values), Math.max(...values)) : [];
  const [low, high] = [axis[0] ?? 0, axis[axis.length - 1] ?? 1];
  const [start, end] = [line[0]?.p.at ?? 0, line[line.length - 1]?.p.at ?? 1];
  const x = (at: number) =>
    end === start ? (PLOT.left + PLOT.right) / 2 : PLOT.left + 6 + ((at - start) / (end - start)) * (PLOT.right - PLOT.left - 12);
  const y = (value: number) => PLOT.bottom - ((value - low) / (high - low || 1)) * (PLOT.bottom - PLOT.top);
  const active = hovered !== null ? line[hovered] : undefined;

  const pointAt = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const at = ((e.clientX - box.left) / box.width) * WIDTH;
    const distances = line.map((d) => Math.abs(x(d.p.at) - at));
    setHovered(distances.indexOf(Math.min(...distances)));
  };

  return (
    <div className="relative rounded border border-[#2c1517] bg-[#090607]">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="block w-full"
        role="img"
        aria-label={names[metric]}
        onPointerMove={pointAt}
        onPointerLeave={() => setHovered(null)}
      >
        {axis.map((value) => (
          <g key={value}>
            <line x1={PLOT.left} x2={PLOT.right} y1={y(value)} y2={y(value)} stroke="#24181a" />
            <text x={PLOT.left - 6} y={y(value) + 3.5} textAnchor="end" fontSize={10} fill="#9c8985">
              {show(metric, value)}
            </text>
          </g>
        ))}
        {line.length > 0 && (
          <text x={x(start)} y={HEIGHT - 7} textAnchor={end === start ? "middle" : "start"} fontSize={10} fill="#9c8985">
            {when(start)}
          </text>
        )}
        {when(start) !== when(end) && (
          <text x={x(end)} y={HEIGHT - 7} textAnchor="end" fontSize={10} fill="#9c8985">
            {when(end)}
          </text>
        )}
        {active && <line x1={x(active.p.at)} x2={x(active.p.at)} y1={PLOT.top} y2={PLOT.bottom} stroke="#6e5a57" />}
        <polyline
          points={line.map((d) => `${x(d.p.at)},${y(d.value)}`).join(" ")}
          fill="none"
          stroke={LINE}
          strokeWidth={2}
          strokeLinejoin="round"
        />
        {line.map((d) => {
          const hollow = changes(d.p, metric).length > 0;
          return (
            <g key={d.p.at}>
              <circle cx={x(d.p.at)} cy={y(d.value)} r={6} fill={SURFACE} />
              <circle
                cx={x(d.p.at)}
                cy={y(d.value)}
                r={hollow ? 3.5 : 4}
                fill={hollow ? SURFACE : LINE}
                stroke={LINE}
                strokeWidth={hollow ? 2 : 0}
              />
            </g>
          );
        })}
      </svg>
      {active && (
        <div
          className="pointer-events-none absolute top-2 z-10 max-w-[240px] rounded border border-[#4a2225] bg-[#120a0c] px-2.5 py-1.5 text-[11px] shadow-lg"
          style={
            x(active.p.at) < WIDTH / 2
              ? { left: `${(x(active.p.at) / WIDTH) * 100 + 2}%` }
              : { right: `${100 - (x(active.p.at) / WIDTH) * 100 + 2}%` }
          }
        >
          <div className="font-mono font-semibold text-[#f3e9dc]">{show(metric, active.value)}</div>
          <div className="text-[#9c8985]">
            {when(active.p.at, true)}
            {active.p.level !== null && ` · ${names.level} ${active.p.level}`}
          </div>
          {changes(active.p, metric).length > 0 && (
            <div className="mt-0.5 text-amber-200">
              {t("progress.changed", { what: changes(active.p, metric).join(", ") })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
