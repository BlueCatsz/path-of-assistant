"use client";

import { type ReactNode, useState } from "react";
import { Loader2, X } from "lucide-react";
import { type AttachedBuildElement, type PassiveWhatIfResult, tryPassive } from "@/lib/api";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import { useNumbers } from "./PassiveRespecPanel";
import WhatIfAnswer from "./WhatIfAnswer";

interface PassiveWhatIfProps {
  sessionId: string | null;
  /** The build as PoB2 saved it. Without one there is nothing to calculate with. */
  buildId: string | undefined;
  takenIds: Set<string>;
  onSelectElement: (el: AttachedBuildElement) => void;
  /** Puts a question about the shown result into the chat box */
  onAskAI: (question: string) => void;
  /** The passive tree; it gets what to do with a clicked passive */
  children: (onSelect: (el: AttachedBuildElement) => void) => ReactNode;
}

/** Around the passive tree: a clicked passive can be taken or refunded on a copy, to see what PoB2 says. */
export default function PassiveWhatIf(props: PassiveWhatIfProps) {
  const { sessionId, buildId, takenIds, onSelectElement, onAskAI, children } = props;
  // With its build: in another chat, or after a sync, the card is gone
  const [picked, setPicked] = useState<{ id: string; name: string; buildId?: string } | null>(null);
  const select = (el: AttachedBuildElement) => {
    onSelectElement(el);
    setPicked(el.data?.type === "start" ? null : { id: String(el.data?.id), name: el.name, buildId });
  };
  return (
    <div className="relative">
      {children(select)}
      {picked && sessionId && buildId && picked.buildId === buildId && (
        <PassiveCard
          key={picked.id}
          sessionId={sessionId}
          passive={picked}
          refund={takenIds.has(picked.id)}
          onAskAI={onAskAI}
          onClose={() => setPicked(null)}
        />
      )}
    </div>
  );
}

interface PassiveCardProps {
  sessionId: string;
  passive: { id: string; name: string };
  refund: boolean;
  onAskAI: (question: string) => void;
  onClose: () => void;
}

function PassiveCard({ sessionId, passive, refund, onAskAI, onClose }: PassiveCardProps) {
  const { t } = useI18n();
  const { percent } = useNumbers();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<PassiveWhatIfResult | null>(null);
  const [error, setError] = useState("");
  const { locName } = useLocalizedGameTexts([passive.name, ...(result ? [result.dps_of] : [])], []);

  const calculate = async () => {
    setBusy(true);
    setError("");
    try {
      setResult(await tryPassive(sessionId, passive.id, refund));
    } catch (err) {
      setError(errorText("swap.failed", err));
    } finally {
      setBusy(false);
    }
  };

  const points = result && `${result.points} ${t(result.points === 1 ? "tree.pt_one" : "tree.pt_many")}`;
  const action = t(refund ? "respec.legend_refund" : "respec.legend_take");
  return (
    <div
      aria-live="polite"
      className="absolute bottom-3 right-3 z-20 w-[300px] max-w-[calc(100%-1.5rem)] space-y-2 rounded-md border border-[#7a5828] bg-[#0e090a]/95 p-2.5 shadow-xl"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="font-display text-xs font-semibold text-[#f3dca4]">{locName(passive.name)}</span>
        <button
          type="button"
          onClick={onClose}
          className="rounded p-0.5 text-[#9c8985] transition hover:bg-[#241214] hover:text-[#f3e9dc]"
          title={t("settings.close")}
          aria-label={t("settings.close")}
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      {result ? (
        <WhatIfAnswer
          title={`${action}: ${points}`}
          result={result}
          locName={locName}
          onAskAI={() =>
            onAskAI(
              t(refund ? "whatif.question_refund" : "whatif.question_take", {
                name: passive.name,
                points: result.points,
                dps: percent(result.dps_pct),
                ehp: percent(result.ehp_pct),
              }) + " "
            )
          }
        />
      ) : (
        <button
          type="button"
          onClick={calculate}
          disabled={busy}
          title={t("swap.body")}
          className="inline-flex items-center gap-1.5 rounded border border-[#b58a42]/80 bg-[#24170c] px-2.5 py-1 text-xs font-semibold text-[#f2d291] transition hover:border-[#ebd094] hover:text-[#fff0c9] disabled:opacity-60"
        >
          {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {t(busy ? "swap.calculating" : refund ? "whatif.refund" : "whatif.take")}
        </button>
      )}
      {error && <p className="text-xs text-rose-200">{error}</p>}
    </div>
  );
}
