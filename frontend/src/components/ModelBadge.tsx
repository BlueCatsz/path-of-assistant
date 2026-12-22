"use client";

import { useEffect, useState } from "react";
import type { ModelMode } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { type CliSetting, getAppSettings } from "@/lib/settings";
import { loadedModels } from "./LocalModels";

/** The AI picked in the settings. Read again when they open or close. */
export function useActiveCli(settingsOpen: boolean): CliSetting | null {
  const [cli, setCli] = useState<CliSetting | null>(null);
  useEffect(() => {
    let current = true;
    getAppSettings()
      .then((settings) => current && setCli(settings.cli))
      .catch(() => {});
    return () => {
      current = false;
    };
  }, [settingsOpen]);
  return cli;
}

interface ModelBadgeProps {
  cli: CliSetting;
  /** The answer mode of the chat: each can use another model */
  mode: ModelMode;
  onClick: () => void;
}

/** Which AI answers, whether it runs on this PC, and what a local one holds in the GPU's memory. */
export default function ModelBadge({ cli, mode, onClick }: ModelBadgeProps) {
  const { t } = useI18n();
  const nameOf = (id: string) => cli.options.find((o) => o.id === id)?.label ?? id;
  const local = cli.tier === "local" || cli.provider === "ollama";
  const model = cli.models?.[cli.provider] || cli.active_models?.[mode] || cli.active_models?.auto || t("model.default");
  const loaded = loadedModels(cli.local_llm);
  const details = [
    t(local ? "model.local_tip" : "model.cloud_tip", { cli: nameOf(cli.provider) }),
    model,
    cli.local_llm?.reachable && `${t("gpu.title")}: ${loaded || t("gpu.free")}`,
    cli.base_url,
    cli.context_profile === "compact" && t("model.compact"),
    `${t("settings.ai_cli_fallback")}: ${cli.fallback ? nameOf(cli.fallback) : t("settings.ai_cli_none")}`,
  ];

  return (
    <button
      type="button"
      onClick={onClick}
      title={details.filter(Boolean).join("\n")}
      aria-label={`${t("model.badge")}: ${model}`}
      className={`inline-flex min-w-[62px] max-w-[290px] items-center gap-1.5 overflow-hidden whitespace-nowrap rounded border px-2 py-1 text-[11px] font-medium transition [@container(max-width:1199px)]:max-w-[170px] ${
        local
          ? "border-emerald-700/60 bg-emerald-950/50 text-emerald-200 hover:border-emerald-500"
          : "border-[#7a5a1e]/70 bg-[#1c1508] text-[#f3dca4] hover:border-[#dfba78]"
      }`}
    >
      <span className={`h-2 w-2 shrink-0 rounded-full ${local ? "bg-emerald-400" : "bg-[#e8c682]"}`} />
      <span className="shrink-0 font-semibold">{local ? t("model.local") : "CLI"}</span>
      <span className="truncate font-mono opacity-90">{model}</span>
      {!local && loaded && (
        <span className="shrink-0 rounded bg-amber-900/70 px-1 text-[10px] font-semibold text-amber-200">
          GPU {cli.local_llm?.vram_gb.toFixed(1)}G
        </span>
      )}
    </button>
  );
}
