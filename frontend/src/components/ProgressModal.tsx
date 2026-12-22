"use client";

import { useEffect, useState } from "react";
import { Loader2, TrendingUp } from "lucide-react";
import { type ProgressPoint, clearProgress, getProgress } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import { METRICS, type Metric, isResistance, useProgressTexts } from "@/lib/useProgressTexts";
import ModalFrame from "./ModalFrame";
import { tone, useNumbers } from "./PassiveRespecPanel";
import ProgressChart, { pointsOf } from "./ProgressChart";

/** Opens the progress window. Only for a build from PoB2 on this PC: its numbers are saved at each refresh. */
export function ProgressButton({ sessionId }: { sessionId: string }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="inline-flex items-center gap-1 rounded border border-[#5c4527] bg-[#18110a] px-2 py-0.5 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78]"
        title={t("progress.title")}
      >
        <TrendingUp className="h-3 w-3" />
        {t("progress.button")}
      </button>
      {open && <ProgressModal sessionId={sessionId} onClose={() => setOpen(false)} />}
    </>
  );
}

/** How the character has grown, from the numbers saved at each refresh from PoB2. */
export default function ProgressModal({ sessionId, onClose }: { sessionId: string; onClose: () => void }) {
  const { t } = useI18n();
  const { percent } = useNumbers();
  const { names, show, changes } = useProgressTexts();
  const [points, setPoints] = useState<ProgressPoint[] | null>(null);
  const [metric, setMetric] = useState<Metric>("dps");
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

  const line = pointsOf(points ?? [], metric);
  const first = line[0]?.value;
  const last = line[line.length - 1]?.value;
  const marked = line.some((d) => changes(d.p, metric).length > 0);

  return (
    <ModalFrame title={t("progress.title")} icon={<TrendingUp />} note={<p>{t("progress.body")}</p>} width="max-w-3xl" onClose={onClose}>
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
                  onClick={() => setMetric(name)}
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
                {line.length > 1 && first > 0 && metric !== "level" && !isResistance(metric) && (
                  <span className={`ml-2 text-xs ${tone(last - first)}`}>{percent(((last - first) / first) * 100)}</span>
                )}
              </p>
            )}
            <ProgressChart key={metric} points={points} metric={metric} />
            {marked && <p className="text-[11px] leading-snug text-[#9c8985]">○ {t("progress.marked")}</p>}
            <ProgressTable points={points} />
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
    </ModalFrame>
  );
}

/** All saved numbers, newest first. */
function ProgressTable({ points }: { points: ProgressPoint[] }) {
  const { t } = useI18n();
  const { names, show, when, changes } = useProgressTexts();
  return (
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
  );
}
