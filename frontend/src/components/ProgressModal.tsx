"use client";

import { useEffect, useState } from "react";
import { Loader2, TrendingUp, X } from "lucide-react";
import { type ProgressPoint, clearProgress, getProgress } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import { tone, useNumbers } from "./PassiveRespecPanel";

const METRICS = ["dps", "life", "energy_shield", "ehp", "level", "fire", "cold", "lightning", "chaos"] as const;
type Metric = (typeof METRICS)[number];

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

/** How the character has grown, from the numbers saved at each refresh from PoB2. */
export default function ProgressModal({ sessionId, onClose }: { sessionId: string; onClose: () => void }) {
  const { lang, t, ts } = useI18n();
  const { number, percent } = useNumbers();
  const [points, setPoints] = useState<ProgressPoint[] | null>(null);
  const [metric, setMetric] = useState<Metric>("dps");
  const [hovered, setHovered] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    getProgress(sessionId)
      .then((list) => current && setPoints(list))
      .catch((err) => {
        if (!current) return;
        setPoints([]);
        setError(errorText("progress.failed", err));
      });
    return () => {
      current = false;
    };
  }, [sessionId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const clear = async () => {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    try {
      setPoints(await clearProgress(sessionId));
      setConfirming(false);
    } catch (err) {
      setError(errorText("progress.failed", err));
    }
  };

  const names: Record<Metric, string> = {
    dps: "DPS",
    life: ts("Life"),
    energy_shield: ts("Energy Shield"),
    ehp: ts("Effective HP"),
    level: t("progress.level"),
    fire: ts("Fire"),
    cold: ts("Cold"),
    lightning: ts("Lightning"),
    chaos: ts("Chaos"),
  };
  const show = (name: Metric, value: number | null) =>
    value === null ? "—" : number(value) + (["fire", "cold", "lightning", "chaos"].includes(name) ? "%" : "");
  const when = (at: number, time = false) =>
    new Date(at * 1000).toLocaleString(lang, { day: "numeric", month: "short", ...(time ? { hour: "2-digit", minute: "2-digit" } : {}) });
  // Another main skill only matters for the damage; the configuration can move every number
  const changes = (p: ProgressPoint, name: Metric) => [
    ...(p.skill_changed && name === "dps" ? [t("progress.main_skill", { name: p.main_skill })] : []),
    ...p.config_changed,
  ];

  const line = (points ?? []).flatMap((p) => (p[metric] === null ? [] : [{ p, value: p[metric] as number }]));
  const values = line.map((d) => d.value);
  const axis = line.length ? ticks(Math.min(...values), Math.max(...values)) : [];
  const [low, high] = [axis[0] ?? 0, axis[axis.length - 1] ?? 1];
  const [start, end] = [line[0]?.p.at ?? 0, line[line.length - 1]?.p.at ?? 1];
  const x = (at: number) =>
    end === start ? (PLOT.left + PLOT.right) / 2 : PLOT.left + 6 + ((at - start) / (end - start)) * (PLOT.right - PLOT.left - 12);
  const y = (value: number) => PLOT.bottom - ((value - low) / (high - low || 1)) * (PLOT.bottom - PLOT.top);
  const active = hovered !== null ? line[hovered] : undefined;
  const first = line[0]?.value;
  const last = line[line.length - 1]?.value;
  const marked = line.some((d) => changes(d.p, metric).length > 0);

  const pointAt = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const at = ((e.clientX - box.left) / box.width) * WIDTH;
    const distances = line.map((d) => Math.abs(x(d.p.at) - at));
    setHovered(distances.indexOf(Math.min(...distances)));
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("progress.title")}
        className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-lg border border-[#4f2428] bg-[#0d0809] shadow-[0_24px_64px_rgba(0,0,0,0.88)]"
      >
        <div className="flex items-start justify-between gap-3 border-b border-[#2a1618] px-5 py-4">
          <div className="flex items-start gap-2.5">
            <TrendingUp className="mt-0.5 h-5 w-5 shrink-0 text-[#dfba78]" />
            <div>
              <h2 className="font-display text-base font-semibold text-[#f3e9dc]">{t("progress.title")}</h2>
              <p className="text-xs text-[#9c8985]">{t("progress.body")}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1.5 text-[#9c8985] transition hover:bg-[#1d1012] hover:text-[#f3e9dc]"
            aria-label={t("settings.close")}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-5 text-xs text-[#dfd8cf]">
          {error && <p className="text-rose-200">{error}</p>}
          {points === null && <Loader2 className="mx-auto h-4 w-4 animate-spin text-[#dfba78]" />}
          {points?.length === 0 && !error && <p className="text-[#9c8985]">{t("progress.empty")}</p>}
          {points && points.length > 0 && (
            <>
              <div className="flex flex-wrap gap-1.5" role="group">
                {METRICS.map((name) => (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={metric === name}
                    onClick={() => {
                      setMetric(name);
                      setHovered(null);
                    }}
                    className={`rounded border px-2 py-0.5 text-[11px] transition ${
                      metric === name
                        ? "border-[#dfba78] bg-[#24170c] text-[#f3dca4]"
                        : "border-[#3a1e20] text-[#b8a5a1] hover:border-[#7a5a32]"
                    }`}
                  >
                    {names[name]}
                  </button>
                ))}
              </div>
              {line.length > 0 && (
                <p className="font-mono text-sm text-[#f3e9dc]">
                  {line.length > 1 && <span className="text-[#9c8985]">{show(metric, first)} → </span>}
                  {show(metric, last)}
                  {line.length > 1 && first > 0 && !["fire", "cold", "lightning", "chaos", "level"].includes(metric) && (
                    <span className={`ml-2 text-xs ${tone(last - first)}`}>{percent(((last - first) / first) * 100)}</span>
                  )}
                </p>
              )}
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
              {marked && <p className="text-[11px] leading-snug text-[#9c8985]">○ {t("progress.marked")}</p>}
              <div className="max-h-44 shrink-0 overflow-auto rounded border border-[#2c1517]">
                <table className="w-full whitespace-nowrap text-right font-mono text-[11px]">
                  <thead className="sticky top-0 bg-[#120a0c] font-sans text-[#9c8985]">
                    <tr>
                      <th scope="col" className="px-1.5 py-1 text-left font-normal">{t("progress.date")}</th>
                      {METRICS.map((name) => (
                        <th key={name} scope="col" className="px-1.5 py-1 font-normal">
                          {names[name]}
                        </th>
                      ))}
                      <th scope="col" className="px-1.5 py-1 text-left font-normal">{t("progress.changes")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...points].reverse().map((p) => (
                      <tr key={p.at} className="border-t border-[#1d1012]">
                        <th scope="row" className="px-1.5 py-1 text-left font-sans font-normal text-[#b8a5a1]">{when(p.at, true)}</th>
                        {METRICS.map((name) => (
                          <td key={name} className="px-1.5 py-1">
                            {show(name, p[name])}
                          </td>
                        ))}
                        <td className="px-1.5 py-1 text-left font-sans text-[#9c8985]">{changes(p, "dps").join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <button
                type="button"
                onClick={clear}
                className={`self-end text-[11px] underline-offset-2 hover:underline ${confirming ? "text-rose-300" : "text-[#8a7672]"}`}
              >
                {t(confirming ? "progress.clear_sure" : "progress.clear")}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
