"use client";

import { MapPin } from "lucide-react";
import type { ClientLogState, MobalyticsBuild } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Where the player is, from the game's log. A level in the log below the build's is an old one: the build's is shown. */
export default function ZoneChip({ log, build }: { log: ClientLogState | null; build: MobalyticsBuild | null }) {
  const { t } = useI18n();
  if (!log?.zone) return null;
  const buildLevel = Number.parseInt(String(build?.level || ""), 10) || 0;
  const logIsOld = Boolean(log.character_level && log.character_level < buildLevel);
  const level = logIsOld ? buildLevel : log.character_level || buildLevel;
  const tip = [
    t("zone.tip"),
    log.character_name && `${t("common.character")}: ${log.character_name}`,
    logIsOld && t("setup.log_stale", { log: log.character_level ?? "?", build: buildLevel }),
  ];

  return (
    <span
      className="inline-flex min-w-0 items-center gap-1 rounded border border-[#321e20] bg-[#190e10] px-2 py-1 text-[11px] text-[#d6c9bf]"
      title={tip.filter(Boolean).join("\n")}
    >
      <MapPin className="h-3 w-3 shrink-0 text-[#dfba78]" />
      <span className="max-w-[160px] truncate">{log.zone}</span>
      {log.area_level ? <span className="text-[#dfba78]">L{log.area_level}</span> : null}
      {level ? <span className="shrink-0 text-[#9c8985]">· Lv {level}</span> : null}
    </span>
  );
}
