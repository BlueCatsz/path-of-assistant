"use client";

import { Sparkles, TriangleAlert } from "lucide-react";
import type { WhatIfResult } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { tone, useNumbers } from "./PassiveRespecPanel";

interface WhatIfAnswerProps {
  /** What was tried */
  title: string;
  result: WhatIfResult;
  /** Skill names in the UI language */
  locName: (name: string) => string;
  onAskAI: () => void;
}

/** PoB2's before and after of one change, without the AI. */
export default function WhatIfAnswer({ title, result, locName, onAskAI }: WhatIfAnswerProps) {
  const { t, ts } = useI18n();
  const { number, percent } = useNumbers();
  const rows = [
    [`DPS (${locName(result.dps_of)})`, result.dps_before, result.dps_after, result.dps_pct],
    ["EHP", result.ehp_before, result.ehp_after, result.ehp_pct],
  ] as const;
  return (
    <div className="space-y-2 text-xs text-[#dfd8cf]">
      <div className="font-semibold text-[#f3dca4]">{title}</div>
      <table className="w-full text-right font-mono">
        <tbody>
          {rows.map(([label, before, after, pct]) => (
            <tr key={label}>
              <th scope="row" className="py-0.5 pr-3 text-left font-sans font-normal text-[#b8a5a1]">
                {label}
              </th>
              <td>{number(before)}</td>
              <td className="px-2 text-[#6e5a57]">→</td>
              <td className="font-semibold text-[#f3e9dc]">{number(after)}</td>
              <td className={`w-20 font-semibold ${tone(pct)}`}>{percent(pct)}</td>
            </tr>
          ))}
          {result.other_stats.map((row) => (
            <tr key={row.label} className="text-[11px]">
              <th scope="row" className="py-0.5 pr-3 text-left font-sans font-normal text-[#9c8985]">
                {row.label}
              </th>
              <td>
                {number(row.before, 2)}
                {row.percent ? "%" : ""}
              </td>
              <td className="px-2 text-[#6e5a57]">→</td>
              <td className={tone(row.better ? 1 : -1)}>
                {number(row.after, 2)}
                {row.percent ? "%" : ""}
              </td>
              <td />
            </tr>
          ))}
        </tbody>
      </table>
      {[...result.breaks, ...result.warnings].map((text) => (
        <p key={text} className="flex gap-1.5 text-[11px] leading-snug text-amber-200">
          <TriangleAlert className="mt-px h-3.5 w-3.5 shrink-0" />
          <span>{ts(text)}</span>
        </p>
      ))}
      <button
        type="button"
        onClick={onAskAI}
        className="inline-flex items-center gap-1.5 rounded border border-[#b58a42]/80 bg-[#24170c] px-2.5 py-1 font-semibold text-[#f2d291] transition hover:border-[#ebd094] hover:text-[#fff0c9]"
      >
        <Sparkles className="h-3.5 w-3.5" />
        {t("swap.ask_ai")}
      </button>
    </div>
  );
}
