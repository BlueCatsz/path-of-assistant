"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeftRight, Loader2 } from "lucide-react";
import { type FittingSupport, type WhatIfResult, getFittingSupports, trySupportSwap } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import ModalFrame from "./ModalFrame";
import { useNumbers } from "./PassiveRespecPanel";
import WhatIfAnswer from "./WhatIfAnswer";

export interface SupportSwap {
  /** The skill's name, and its number in PoB2 when the import knows it */
  skill: string;
  group?: number;
  old: string;
  linked: string[];
}

/** On a support gem's card: opens the window. The card itself reacts to clicks too, so the click stops here. */
export function SupportSwapButton({ gemName, onClick }: { gemName: string; onClick: () => void }) {
  const { t } = useI18n();
  return (
    <button
      type="button"
      title={t("swap.button")}
      aria-label={`${t("swap.button")} (${gemName})`}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      className="shrink-0 rounded p-1 text-[#8a7672] transition hover:bg-[#2a1719] hover:text-[#dfba78]"
    >
      <ArrowLeftRight className="h-3 w-3" />
    </button>
  );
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
  const { lang, t } = useI18n();
  const { percent } = useNumbers();
  const [supports, setSupports] = useState<FittingSupport[] | null>(null);
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<FittingSupport | null>(null);
  const [result, setResult] = useState<WhatIfResult | null>(null);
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

  return (
    <ModalFrame
      title={t("swap.title")}
      icon={<ArrowLeftRight />}
      note={
        <>
          <p className="text-[#dfd8cf]">{t("swap.instead", { skill: locName(swap.skill), gem: locName(swap.old) })}</p>
          <p>{t("swap.body")}</p>
        </>
      }
      onClose={onClose}
    >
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
            <div className="rounded border border-[#4a2225] bg-[#120a0c] p-3">
              <WhatIfAnswer
                title={picked.localized_name}
                result={result}
                locName={locName}
                onAskAI={() =>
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
              />
            </div>
          )}
        </div>
      </div>
    </ModalFrame>
  );
}
