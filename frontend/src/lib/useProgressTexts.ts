"use client";

import type { ProgressPoint } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export const METRICS = ["dps", "life", "energy_shield", "ehp", "level", "fire", "cold", "lightning", "chaos"] as const;
export type Metric = (typeof METRICS)[number];
export const isResistance = (name: Metric) => ["fire", "cold", "lightning", "chaos"].includes(name);

/** How the numbers of a character's progress are written: in the chart, in its hint and in the table. */
export function useProgressTexts() {
  const { lang, t, ts } = useI18n();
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
    value === null ? "—" : value.toLocaleString(lang, { maximumFractionDigits: 0 }) + (isResistance(name) ? "%" : "");
  const when = (at: number, time = false) =>
    new Date(at * 1000).toLocaleString(lang, { day: "numeric", month: "short", ...(time ? { hour: "2-digit", minute: "2-digit" } : {}) });
  // Another main skill only matters for the damage; the configuration can move every number
  const changes = (p: ProgressPoint, name: Metric) => [
    ...(p.skill_changed && name === "dps" ? [t("progress.main_skill", { name: p.main_skill })] : []),
    ...p.config_changed,
  ];
  return { names, show, when, changes };
}
