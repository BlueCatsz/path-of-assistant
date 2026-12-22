"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeftRight, Loader2, Sparkles, TriangleAlert, X } from "lucide-react";
import { type FittingSupport, type SupportSwapResult, getFittingSupports, trySupportSwap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import { tone, useNumbers } from "./PassiveRespecPanel";

export interface SupportSwap {
  /** The skill's name, and its number in PoB2 when the import knows it */
  skill: string;
  group?: number;
  old: string;
  linked: string[];
}

interface SupportSwapModalProps {
  sessionId: string;
  swap: SupportSwap;
  /** Gem names in the UI language */
  locName: (name: string) => string;
  onClose: () => void;
  /** Puts a question about the shown result into the chat box */
  onAskAI: (question: string) => void;
}

/** "What if I use another support gem here?": PoB2's before and after, without the AI. */
export default function SupportSwapModal({ sessionId, swap, locName, onClose, onAskAI }: SupportSwapModalProps) {
  const { lang, t, ts } = useI18n();
  const { number, percent } = useNumbers();
  const [supports, setSupports] = useState<FittingSupport[] | null>(null);
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<FittingSupport | null>(null);
  const [result, setResult] = useState<SupportSwapResult | null>(null);
  const [error, setError] = useState("");
  // Bumped with every pick, so a slow answer for the previous gem is dropped
  const requestRef = useRef(0);

  useEffect(() => {
    let current = true;
    getFittingSupports(swap.skill, lang)
      .then((list) => current && setSupports(list.filter((gem) => !swap.linked.includes(gem.name))))
      .catch((err) => {
        if (!current) return;
        setSupports([]);
        setError(errorText("swap.failed", err));
      });
    return () => {
      current = false;
    };
  }, [swap, lang]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const shown = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    return (supports ?? []).filter((gem) => {
      const text = `${gem.name} ${gem.localized_name} ${gem.effects.join(" ")}`.toLowerCase();
      return words.every((word) => text.includes(word));
    });
  }, [supports, search]);

  const pick = async (gem: FittingSupport) => {
    const request = ++requestRef.current;
    setPicked(gem);
    setResult(null);
    setError("");
    try {
      const answer = await trySupportSwap(sessionId, swap.group ? `#${swap.group}` : swap.skill, swap.old, gem.name);
      if (request === requestRef.current) setResult(answer);
    } catch (err) {
      if (request === requestRef.current) setError(errorText("swap.failed", err));
    }
  };

  const rows = result
    ? ([
        [`DPS (${locName(result.dps_of)})`, result.dps_before, result.dps_after, result.dps_pct],
        ["EHP", result.ehp_before, result.ehp_after, result.ehp_pct],
      ] as const)
    : [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("swap.title")}
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-lg border border-[#4f2428] bg-[#0d0809] shadow-[0_24px_64px_rgba(0,0,0,0.88)]"
      >
        <div className="flex items-start justify-between gap-3 border-b border-[#2a1618] px-5 py-4">
          <div className="flex items-start gap-2.5">
            <ArrowLeftRight className="mt-0.5 h-5 w-5 shrink-0 text-[#dfba78]" />
            <div>
              <h2 className="font-display text-base font-semibold text-[#f3e9dc]">{t("swap.title")}</h2>
              <p className="text-xs text-[#dfd8cf]">
                {t("swap.instead", { skill: locName(swap.skill), gem: locName(swap.old) })}
              </p>
              <p className="text-xs text-[#9c8985]">{t("swap.body")}</p>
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

        <div className="flex min-h-0 flex-1 flex-col gap-3 p-5">
          <input
            autoFocus
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t("swap.search")}
            aria-label={t("swap.search")}
            className="w-full rounded border border-[#3a1e20] bg-[#070506] px-3 py-2 text-xs text-[#e6ddd4] placeholder:text-[#695552] focus:border-[#9a2c2c] focus:outline-none"
          />
          <ul className="min-h-[9rem] flex-1 overflow-y-auto rounded border border-[#2c1517] bg-[#090607]">
            {supports === null ? (
              <li className="flex justify-center p-4">
                <Loader2 className="h-4 w-4 animate-spin text-[#dfba78]" />
              </li>
            ) : (
              shown.length === 0 && <li className="p-3 text-xs text-[#9c8985]">{t("swap.none")}</li>
            )}
            {shown.map((gem) => (
              <li key={gem.name}>
                <button
                  type="button"
                  aria-pressed={picked?.name === gem.name}
                  onClick={() => pick(gem)}
                  title={gem.effects.join("\n")}
                  className={`block w-full border-b border-[#1d1012] px-3 py-1.5 text-left text-xs transition ${
                    picked?.name === gem.name ? "bg-[#24170c] text-[#f3dca4]" : "text-[#dfd8cf] hover:bg-[#1c1012]"
                  }`}
                >
                  <span className="font-medium">{gem.localized_name}</span>
                  {gem.localized_name !== gem.name && (
                    <span className="ml-1 text-[10px] text-[#8a7672]">({gem.name})</span>
                  )}
                  <span className="block truncate text-[10.5px] text-[#9c8985]">{gem.effects.join(" · ")}</span>
                </button>
              </li>
            ))}
          </ul>

          <div aria-live="polite">
            {picked && !result && !error && (
              <p className="flex items-center gap-2 text-xs text-[#b8a5a1]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {t("swap.calculating")}
              </p>
            )}
            {error && <p className="text-xs text-rose-200">{error}</p>}
            {picked && result && (
              <div className="space-y-2 rounded border border-[#4a2225] bg-[#120a0c] p-3 text-xs text-[#dfd8cf]">
                <div className="font-semibold text-[#f3dca4]">{picked.localized_name}</div>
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
                  onClick={() =>
                    onAskAI(
                      t("swap.question", {
                        skill: swap.skill,
                        old: swap.old,
                        gem: picked.name,
                        dps: percent(result.dps_pct),
                        ehp: percent(result.ehp_pct),
                      }) + " "
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded border border-[#b58a42]/80 bg-[#24170c] px-2.5 py-1 font-semibold text-[#f2d291] transition hover:border-[#ebd094] hover:text-[#fff0c9]"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  {t("swap.ask_ai")}
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
