"use client";

import { useEffect, useState } from "react";
import { History, Loader2, Sparkles } from "lucide-react";
import { type RecentItem, getRecentItems } from "@/lib/api";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import { VerdictWarning, useVerdict } from "./MiniVerdict";

interface RecentItemsProps {
  sessionId: string;
  /** Anything that makes the shown numbers old: another build, a newly compared item */
  version: unknown;
  onPick: (rawText: string) => void;
  onAskAI: (question: string) => void;
  askAIDisabled: boolean;
}

function RecentRow({ item, name, onPick }: { item: RecentItem; name: string; onPick: () => void }) {
  const { t } = useI18n();
  const { look, changes } = useVerdict(item.comparison);
  return (
    <button
      type="button"
      onClick={onPick}
      title={t("mini.open_card")}
      className="flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-left text-[11px] transition hover:bg-[#1c1012]"
    >
      <span className={`shrink-0 font-bold ${look.cls}`} title={t(look.label)}>
        {look.sign}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[#efe6da]">{name}</span>
        <span className={`block truncate font-mono text-[10px] ${look.cls}`}>{changes}</span>
      </span>
      <VerdictWarning comparison={item.comparison} />
    </button>
  );
}

/** The items compared since the app was started, the better ones of each slot first. Calculated when opened. */
export default function RecentItems({ sessionId, version, onPick, onAskAI, askAIDisabled }: RecentItemsProps) {
  const { t, ts } = useI18n();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<RecentItem[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    let current = true;
    getRecentItems(sessionId)
      .then((list) => {
        if (!current) return;
        setItems(list);
        setError("");
      })
      .catch((err) => current && setError(errorText("err.parse", err)));
    return () => {
      current = false;
    };
  }, [open, sessionId, version]);

  const nameOf = (item: RecentItem) => item.comparison.candidate.name || item.comparison.candidate.base_type || "";
  const { locName } = useLocalizedGameTexts((items ?? []).map(nameOf).filter(Boolean), []);
  const bySlot = new Map<string, RecentItem[]>();
  for (const item of items ?? []) {
    const slot = item.comparison.matched_slot_label;
    bySlot.set(slot, [...(bySlot.get(slot) ?? []), item]);
  }

  return (
    <details
      className="rounded-lg border border-[#2c191b] bg-[#100809] p-2.5"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="flex cursor-pointer items-center gap-1.5 text-[11px] font-semibold text-[#c5b4ad]">
        <History className="h-3 w-3 text-[#dfba78]" />
        {t("recent.title")}
        {open && !items && !error && <Loader2 className="h-3 w-3 animate-spin" />}
      </summary>
      {error && <p className="mt-2 text-[11px] text-rose-200">{error}</p>}
      {items?.length === 0 && <p className="mt-2 text-[11px] text-[#9b8984]">{t("recent.none")}</p>}
      {[...bySlot].map(([slot, list]) => (
        <section key={slot} className="mt-2">
          <div className="flex items-center justify-between gap-2 border-b border-[#241416] pb-0.5">
            <h4 className="text-[10.5px] font-semibold text-[#dfba78]">{ts(slot)}</h4>
            {list.length > 1 && (
              <button
                type="button"
                disabled={askAIDisabled}
                onClick={() => onAskAI([t("recent.question"), ...list.map((item) => item.raw_text)].join("\n\n"))}
                className="inline-flex items-center gap-1 text-[10.5px] text-[#dfba78] hover:underline disabled:opacity-50"
              >
                <Sparkles className="h-2.5 w-2.5" />
                {t("recent.ask_ai")}
              </button>
            )}
          </div>
          {list.map((item) => (
            <RecentRow key={item.raw_text} item={item} name={locName(nameOf(item))} onPick={() => onPick(item.raw_text)} />
          ))}
        </section>
      ))}
    </details>
  );
}
