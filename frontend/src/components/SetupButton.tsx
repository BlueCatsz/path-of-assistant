"use client";

import { Sparkles } from "lucide-react";
import { useI18n } from "@/lib/i18n";

const LOOK = {
  topBar: {
    button: "shrink-0 gap-1.5 whitespace-nowrap px-2.5 py-1.5",
    label: "[@container(min-width:1060px)]:inline",
  },
  chatBar: { button: "gap-1 px-2 py-1", label: "lg:inline" },
} as const;

/** Opens the Setup window. */
export default function SetupButton({ place, onClick }: { place: keyof typeof LOOK; onClick: () => void }) {
  const { t } = useI18n();
  return (
    <button
      onClick={onClick}
      className={`inline-flex items-center rounded border border-[#5c4527]/70 bg-[#18110a] text-xs font-medium text-[#dfba78] transition hover:border-[#c89b54] ${LOOK[place].button}`}
      title={t("nav.setup_tip")}
      aria-label={t("nav.setup")}
    >
      <Sparkles className="h-3.5 w-3.5" />
      <span className={`hidden ${LOOK[place].label}`}>{t("nav.setup")}</span>
    </button>
  );
}
