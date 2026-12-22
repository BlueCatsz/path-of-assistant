"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { copyText } from "@/lib/clipboard";
import { useI18n } from "@/lib/i18n";
import { LocalLlmStatus, unloadLocalLlm } from "@/lib/settings";
import { type MessageKey, errorText } from "@/lib/translate";

/** Models that leave room for the game in the GPU's memory, smallest first */
const MODELS: { id: string; gb: string; note: MessageKey }[] = [
  { id: "qwen2.5:3b", gb: "2.5", note: "localmodel.small" },
  { id: "qwen2.5-coder:7b", gb: "5.3", note: "localmodel.medium" },
  { id: "qwen2.5-coder:14b", gb: "9", note: "localmodel.large" },
];

/** Recommended models for Ollama, each with a button that copies its download command. */
export function LocalModelList() {
  const { t } = useI18n();
  const [copied, setCopied] = useState("");
  const [failed, setFailed] = useState("");

  const copy = async (command: string) => {
    const ok = await copyText(command);
    setCopied(ok ? command : "");
    setFailed(ok ? "" : command);
    if (ok) setTimeout(() => setCopied((now) => (now === command ? "" : now)), 1500);
  };

  return (
    <div className="space-y-1 text-[11px]">
      <div className="font-semibold text-[#dfba78]">{t("localmodel.title")}</div>
      {MODELS.map(({ id, gb, note }) => {
        const command = `ollama pull ${id}`;
        const done = copied === command;
        return (
          <div key={id} className="flex items-center justify-between gap-2 rounded border border-[#2c191a] bg-[#120b0c] px-2 py-1">
            <span className="min-w-0 text-[#9c8985]">
              <code className="text-[#f3dca4]">{id}</code> ({gb} GB) {t(note)}
            </span>
            <button
              type="button"
              onClick={() => void copy(command)}
              title={command}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-[#3a2224] px-1.5 py-0.5 text-[10px] text-[#c9bcb0] hover:border-[#b58a42]"
            >
              {done ? <Check className="h-2.5 w-2.5 text-emerald-400" /> : <Copy className="h-2.5 w-2.5" />}
              {t(done ? "common.copied" : "common.copy")}
            </button>
          </div>
        );
      })}
      {failed && <p className="text-amber-200">{t("localmodel.copy_failed", { cmd: failed })}</p>}
    </div>
  );
}

/** "qwen2.5-coder:7b (5.3 GB)": what the local AI holds in the GPU's memory, "" when nothing. */
export const loadedModels = (status?: LocalLlmStatus | null): string =>
  status?.loaded_count ? `${status.loaded_models.map((m) => m.name).join(", ")} (${status.vram_gb.toFixed(1)} GB)` : "";

/** What the local AI holds in the GPU's memory, with a button to free it for the game. */
export function LocalGpuMemory({ status, onChange }: { status: LocalLlmStatus; onChange: (status: LocalLlmStatus) => void }) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const loaded = loadedModels(status);

  const unload = async () => {
    setBusy(true);
    setError("");
    try {
      const { errors, status: next } = await unloadLocalLlm();
      onChange(next);
      if (errors.length > 0) setError(errorText("err.unload", errors.join("; ")));
    } catch (err) {
      setError(errorText("err.unload", err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="text-xs">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <span className="font-semibold text-[#f3e9dc]">{t("gpu.title")}: </span>
          <span className={loaded ? "text-amber-300" : status.reachable ? "text-emerald-300" : "text-[#9c8985]"}>
            {loaded || t(status.reachable ? "gpu.free" : "gpu.offline")}
          </span>
        </div>
        {loaded && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void unload()}
            className="shrink-0 rounded border border-amber-700/70 bg-amber-950/50 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:border-amber-500 disabled:opacity-50"
          >
            {t("gpu.unload")}
          </button>
        )}
      </div>
      {error && <p className="mt-1 text-rose-200">{error}</p>}
    </div>
  );
}
