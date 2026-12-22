"use client";

import { AlertTriangle, Loader2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { statLabel } from "@/lib/translate";
import type { OverlayComparisonResult } from "@/lib/api";

const LOOK = {
  upgrade: { sign: "▲", label: "cmp.upgrade", cls: "text-emerald-300" },
  downgrade: { sign: "▼", label: "cmp.downgrade", cls: "text-rose-300" },
  sidegrade: { sign: "=", label: "cmp.sidegrade", cls: "text-[#f2d291]" },
  inspect: { sign: "?", label: "cmp.inspect", cls: "text-zinc-300" },
} as const;

const RESISTANCES = [
  ["fire", "Fire"],
  ["cold", "Cold"],
  ["lightning", "Lightning"],
  ["chaos", "Chaos"],
] as const;

/** One decimal below 10, none above: the line is short */
const signed = (n: number, unit = "") =>
  `${n > 0 ? "+" : ""}${Math.abs(n) < 10 ? Math.round(n * 10) / 10 : Math.round(n)}${unit}`;

/** The last comparison as one short line in the mini bar. A click opens the full card. */
export default function MiniVerdict({
  comparison,
  onOpen,
}: {
  comparison: OverlayComparisonResult;
  onOpen: () => void;
}) {
  const { t, ts } = useI18n();
  const look = LOOK[comparison.verdict] ?? LOOK.inspect;
  const { character, dps, resistances, highlights } = comparison.deltas;

  // PoB2's numbers for the character first; the ones read from the item's own lines without it
  const parts: string[] = [];
  if (character?.dps_pct) parts.push(`${signed(character.dps_pct, "%")} DPS`);
  else if (!character && dps) parts.push(`${signed(dps.pct, "%")} ${t("cmp.weapon_dps")}`);
  if (character?.ehp_before && character.ehp_after !== undefined) {
    const pct = (character.ehp_after / character.ehp_before - 1) * 100;
    if (Math.abs(pct) >= 0.1) parts.push(`${signed(pct, "%")} EHP`);
  }
  const totals = character?.resistance_totals;
  RESISTANCES.map(([key, label]) => ({
    label,
    change: totals ? (totals[key] ? totals[key].after - totals[key].before : 0) : resistances?.[key] ?? 0,
  }))
    .filter((r) => r.change !== 0)
    .sort((a, b) => Math.abs(b.change) - Math.abs(a.change))
    .forEach((r) => parts.push(`${signed(r.change, "%")} ${ts(r.label)}`));
  if (!character && highlights?.max_life) parts.push(`${signed(highlights.max_life)} ${statLabel("max_life")}`);
  if (highlights?.movement_speed) {
    parts.push(`${signed(highlights.movement_speed, "%")} ${statLabel("movement_speed")}`);
  }

  if (!comparison.equipped) {
    const noBuild = comparison.character_unavailable?.code === "no_build";
    parts.splice(0, parts.length, t(noBuild ? "overlay.no_build" : "mini.empty_slot"));
  }
  const slot = comparison.matched_slot ? `${ts(comparison.matched_slot_label)}: ` : "";
  const line = `${slot}${parts.join(" · ") || t(look.label)}`;
  const broken = comparison.resistance_impact.filter((r) => r.status === "drops_below_cap");

  return (
    <button
      type="button"
      onClick={onOpen}
      data-verdict={comparison.verdict}
      title={[`${t(look.label)} · ${line}`, ...comparison.warnings.map((w) => ts(w)), t("mini.open_card")].join("\n")}
      className={`flex min-w-0 flex-1 items-center gap-1 text-left text-[11px] font-medium ${look.cls}`}
    >
      <span className="shrink-0 font-bold">{look.sign}</span>
      <span className="truncate">{line}</span>
      {comparison.character_pending && !character ? <Loader2 className="h-2.5 w-2.5 shrink-0 animate-spin" /> : null}
      {comparison.warnings.length > 0 && (
        <span className="flex shrink-0 items-center gap-0.5 rounded border border-rose-500/50 bg-rose-500/15 px-1 font-mono text-[10px] text-rose-200">
          <AlertTriangle className="h-2.5 w-2.5" />
          {broken.map((r) => `${ts(r.label)} ${r.projected}%`).join(" ")}
        </span>
      )}
    </button>
  );
}
