"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  FileCode2,
  FolderCheck,
  Loader2,
  MapPin,
  MessageSquarePlus,
  RefreshCw,
  ScrollText,
  Settings,
  Upload,
  X,
} from "lucide-react";
import {
  MobalyticsBuild,
  SetupStatus,
  getSetupStatus,
  parseMobalyticsHtml,
  syncLocalPoB2Build,
  uploadBuildGuide,
} from "@/lib/api";
import { LocalLlmStatus, getLocalLlmStatus, unloadLocalLlm } from "@/lib/settings";
import { copyText } from "@/lib/clipboard";

export const ONBOARDING_STORAGE_KEY = "poa_onboarding_done";

interface SetupWizardModalProps {
  isOpen: boolean;
  sessionId: string | null;
  onClose: () => void;
  onBuildSynced: (build: MobalyticsBuild) => void;
  onImportUrlOrCode: (source: string) => Promise<{ ok: boolean; error?: string }>;
  onOpenSettings: (section?: "ai" | "price" | "general") => void;
  onStartFreshChat: () => void;
}

export default function SetupWizardModal({
  isOpen,
  sessionId,
  onClose,
  onBuildSynced,
  onImportUrlOrCode,
  onOpenSettings,
  onStartFreshChat,
}: SetupWizardModalProps) {
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [vram, setVram] = useState<LocalLlmStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [unloading, setUnloading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [selectedBuildPath, setSelectedBuildPath] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [guideUrl, setGuideUrl] = useState("");
  const [importingGuide, setImportingGuide] = useState(false);
  const [uploadingGuide, setUploadingGuide] = useState(false);
  const [copiedPull, setCopiedPull] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const refreshStatus = useCallback(async (sid: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const [next, vramStatus] = await Promise.all([
        getSetupStatus(sid),
        getLocalLlmStatus().catch(() => null),
      ]);
      setStatus(next);
      setVram(vramStatus);
      if (next.pob2.builds.length > 0) {
        setSelectedBuildPath((prev) =>
          prev && next.pob2.builds.some((b) => b.path === prev) ? prev : next.pob2.builds[0].path
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not check setup.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    setNotice(null);
    refreshStatus(sessionId);
  }, [isOpen, sessionId, refreshStatus]);

  if (!isOpen) return null;

  const markDoneAndClose = () => {
    try {
      window.localStorage.setItem(ONBOARDING_STORAGE_KEY, "1");
    } catch {
      // ignore
    }
    onClose();
  };

  const handleSyncSelected = async () => {
    setSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const parsed = await syncLocalPoB2Build(sessionId, selectedBuildPath || null);
      onBuildSynced(parsed);
      setNotice(`Synced ${parsed.title}.`);
      await refreshStatus(parsed.session?.id || sessionId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sync failed.");
    } finally {
      setSyncing(false);
    }
  };

  const handleImportFullUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    const value = guideUrl.trim();
    if (!value) return;
    setImportingGuide(true);
    setError(null);
    setNotice(null);
    try {
      const res = await onImportUrlOrCode(value);
      if (res.ok) {
        setGuideUrl("");
        setNotice("Full build imported.");
        await refreshStatus(sessionId);
      } else {
        setError(res.error || "Could not import this link or code.");
      }
    } catch (err) {
      // A thrown import (network down, server error) used to stop the spinner with no message.
      setError(err instanceof Error ? err.message : "Could not import this link or code.");
    } finally {
      setImportingGuide(false);
    }
  };

  const handleUploadGuideFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setUploadingGuide(true);
    setError(null);
    setNotice(null);
    try {
      if (/\.html?$/i.test(file.name)) {
        const html = await file.text();
        const parsed = await parseMobalyticsHtml(html, file.name, sessionId);
        onBuildSynced(parsed);
        const noteLen = parsed.guide_notes?.trim().length || 0;
        setNotice(
          `Imported saved HTML "${parsed.title}" (${parsed.variants.length} variant(s)${noteLen ? " + written guide notes" : ""}).`
        );
        await refreshStatus(parsed.session?.id || sessionId);
        return;
      }
      if (!sessionId) {
        setError("Sync a PoB2 build first before attaching a .build/.zip guide.");
        return;
      }
      const guide = await uploadBuildGuide(sessionId, file);
      setNotice(guide ? `Guide attached (${guide.stages.length} stages).` : "Guide attached.");
      await refreshStatus(sessionId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid guide file.");
    } finally {
      setUploadingGuide(false);
    }
  };

  const handleUnload = async () => {
    setUnloading(true);
    try {
      const res = await unloadLocalLlm();
      setVram(res.status);
      setNotice(res.unloaded.length ? `Unloaded ${res.unloaded.join(", ")}.` : "GPU memory already free.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unload failed.");
    } finally {
      setUnloading(false);
    }
  };

  const badge = (label: string, tone: "green" | "amber" | "red" | "zinc") => {
    const styles = {
      green: "bg-emerald-950/70 text-emerald-300",
      amber: "bg-amber-950/70 text-amber-300",
      red: "bg-red-950/70 text-red-300",
      zinc: "bg-zinc-900 text-zinc-400",
    };
    return (
      <span className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${styles[tone]}`}>
        {label}
      </span>
    );
  };

  const isLocal = status?.ai.tier === "local";
  const pobOk = Boolean(status?.pob2.found && status?.pob2.builds_count > 0);
  const buildLoaded = Boolean(status?.session.has_build);
  const logOk = Boolean(status?.client_log.found);
  const guideLoaded = Boolean(status?.session.has_guide);
  const vramLoaded = Boolean(vram && vram.loaded_count > 0);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Setup Checklist"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    >
      <div className="flex max-h-[88vh] w-full max-w-xl flex-col overflow-hidden rounded-xl border border-[#4a2626] bg-[#11080a] text-[#e8dcd5] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#2e1718] px-5 py-3.5">
          <div>
            <h2 className="font-display text-base font-semibold text-[#dfba78]">Setup Checklist</h2>
            <p className="text-[11px] text-[#9c8985]">Sync PoB2, verify files, and pick your AI.</p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => refreshStatus(sessionId)}
              disabled={loading}
              className="rounded border border-[#3a1e20] bg-[#180d0f] p-1.5 text-[#c7b5ae] hover:border-[#c89b54] disabled:opacity-50"
              aria-label="Refresh status"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={markDoneAndClose}
              className="rounded border border-[#3a1e20] bg-[#180d0f] p-1.5 text-[#c7b5ae] hover:border-[#9a2c2c] hover:text-white"
              aria-label="Close setup wizard"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto px-5 py-3.5 text-xs">
          {error && (
            <div className="flex items-center gap-2 rounded border border-red-800/70 bg-red-950/50 px-3 py-1.5 text-red-200">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {notice && (
            <div className="flex items-center gap-2 rounded border border-emerald-700/70 bg-emerald-950/40 px-3 py-1.5 text-emerald-200">
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              <span>{notice}</span>
            </div>
          )}

          {loading && !status ? (
            <div className="flex items-center justify-center gap-2 py-8 text-[#a89690]">
              <Loader2 className="h-4 w-4 animate-spin text-[#dfba78]" />
              <span>Checking…</span>
            </div>
          ) : status ? (
            <>
              {/* 1. PoB2 */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <FolderCheck className={`h-4 w-4 ${buildLoaded ? "text-emerald-400" : "text-[#dfba78]"}`} />
                    <span>1. PoB2 Build</span>
                  </div>
                  {badge(
                    buildLoaded
                      ? `Lv ${status.session.build_level ?? "?"}`
                      : pobOk
                      ? `${status.pob2.builds_count} found`
                      : "Missing",
                    buildLoaded ? "green" : pobOk ? "amber" : "red"
                  )}
                </div>
                <p className="mt-1 truncate text-[11px] text-[#9c8985]">
                  {buildLoaded
                    ? status.session.build_title
                    : status.pob2.found
                    ? status.pob2.install_dir
                    : "Not detected — set POB2_BUILDS_DIR or paste pobb.in below."}
                </p>
                {status.pob2.builds.length > 0 && (
                  <div className="mt-2 flex items-center gap-2">
                    <select
                      value={selectedBuildPath}
                      onChange={(e) => setSelectedBuildPath(e.target.value)}
                      className="min-w-0 flex-1 rounded border border-[#3a1e20] bg-[#0e0708] px-2 py-1 text-xs text-[#e8dcd5]"
                    >
                      {status.pob2.builds.map((b, i) => (
                        <option key={b.path} value={b.path}>
                          {b.name} {i === 0 ? "(newest)" : ""}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={handleSyncSelected}
                      disabled={syncing}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded border border-[#b58a42] bg-[#24170c] px-2.5 py-1 font-semibold text-[#f2d291] hover:border-[#ebd094] disabled:opacity-60"
                    >
                      {syncing ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
                      Sync
                    </button>
                  </div>
                )}
              </section>

              {/* 2. Client.txt */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <MapPin className={`h-4 w-4 ${logOk ? "text-emerald-400" : "text-[#dfba78]"}`} />
                    <span>2. Game Log (Client.txt)</span>
                  </div>
                  {badge(
                    status.client_log.stale_vs_build ? "Old level ignored" : logOk ? "OK" : "Optional",
                    status.client_log.stale_vs_build ? "amber" : logOk ? "green" : "zinc"
                  )}
                </div>
                <p className="mt-1 truncate text-[11px] text-[#9c8985]">
                  {logOk
                    ? `${status.client_log.zone || "Connected"}${status.client_log.area_level ? ` (L${status.client_log.area_level})` : ""}${
                        status.client_log.stale_vs_build
                          ? ` · log says Lv ${status.client_log.character_level}, using PoB2 Lv ${status.session.build_level}`
                          : ""
                      }`
                    : "Optional: set POE2_CLIENT_TXT in backend/.env."}
                </p>
              </section>

              {/* 3. Guide */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <ScrollText className={`h-4 w-4 ${guideLoaded ? "text-emerald-400" : "text-[#dfba78]"}`} />
                    <span>3. Build Guide (Optional)</span>
                  </div>
                  {badge(
                    guideLoaded ? `${status.session.guide_stages_count} stages` : "Optional",
                    guideLoaded ? "green" : "zinc"
                  )}
                </div>
                <p className="mt-1 text-[11px] text-[#9c8985]">
                  {guideLoaded
                    ? `${status.session.guide_name} · ${status.session.guardrails_count} active guardrails`
                    : "Import pobb.in, a .build/.zip, or a browser-saved Mobalytics .html (Ctrl+S → HTML Only for full notes)."}
                </p>
                <form onSubmit={handleImportFullUrl} className="mt-2 flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={guideUrl}
                    onChange={(e) => setGuideUrl(e.target.value)}
                    placeholder="Full Mobalytics URL or pobb.in…"
                    className="min-w-[160px] flex-1 rounded border border-[#3a1e20] bg-[#0e0708] px-2 py-1 text-xs text-[#e8dcd5] placeholder-[#6f5d57]"
                  />
                  <button
                    type="submit"
                    disabled={importingGuide || !guideUrl.trim()}
                    className="inline-flex items-center gap-1 rounded border border-[#5c4527] bg-[#1e140c] px-2.5 py-1 font-medium text-[#dfba78] hover:border-[#c89b54] disabled:opacity-50"
                  >
                    {importingGuide ? <Loader2 className="h-3 w-3 animate-spin" /> : <FileCode2 className="h-3 w-3" />}
                    Import
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".build,.zip,.json,.html,.htm"
                    onChange={handleUploadGuideFile}
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploadingGuide}
                    className="inline-flex items-center gap-1 rounded border border-[#3a1e20] bg-[#130a0b] px-2.5 py-1 text-[#d1c5be] hover:border-[#c89b54] disabled:opacity-50"
                  >
                    {uploadingGuide ? <Loader2 className="h-3 w-3 animate-spin" /> : <Upload className="h-3 w-3" />}
                    .build/.zip/.html
                  </button>
                </form>
              </section>

              {/* 4. AI & VRAM */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <Cpu className={`h-4 w-4 ${!status.ai.warning ? "text-emerald-400" : "text-amber-400"}`} />
                    <span>4. AI &amp; GPU Memory</span>
                  </div>
                  {badge(isLocal ? "LOCAL" : "CLI", isLocal ? "green" : "amber")}
                </div>
                <p className="mt-1 text-[11px] text-[#9c8985]">
                  <strong className="text-[#e8dcd5]">{status.ai.provider}</strong> ·{" "}
                  <code className="text-[#dfba78]">{status.ai.active_model || "default"}</code> ·{" "}
                  {vramLoaded
                    ? `VRAM: ${vram?.vram_gb.toFixed(1)} GB (${vram?.loaded_models.map((m) => m.name).join(", ")})`
                    : "VRAM: unloaded (0 GB)"}
                </p>
                {status.ai.warning && (
                  <p className="mt-1.5 text-[11px] text-amber-300">{status.ai.warning}</p>
                )}
                {isLocal &&
                  status.ai.recommended_local_models &&
                  status.ai.recommended_local_models.length > 0 && (
                    <div className="mt-2 space-y-1 rounded border border-[#2d1a1b] bg-[#11080a] p-2 text-[10px]">
                      <div className="font-semibold text-[#dfba78]">
                        {status.ai.available_models.length === 0
                          ? "No local models installed — gaming-friendly picks:"
                          : "Gaming-friendly local models (low stutter alongside PoE 2):"}
                      </div>
                      {status.ai.recommended_local_models.map((m) => {
                        const cmd = `ollama pull ${m.id}`;
                        return (
                          <div key={m.id} className="flex items-center justify-between gap-2">
                            <div className="min-w-0 truncate text-[#b8a7a1]" title={m.note}>
                              <code className="text-[#f3dca4]">{m.id}</code> · {m.vram_gb} GB · {m.tier}
                            </div>
                            <button
                              type="button"
                              onClick={() => {
                                void copyText(cmd).then((ok) => {
                                  if (!ok) {
                                    setError(`Could not copy. Run this in a terminal: ${cmd}`);
                                    return;
                                  }
                                  setCopiedPull(cmd);
                                  setTimeout(() => setCopiedPull(null), 1500);
                                });
                              }}
                              className="inline-flex shrink-0 items-center gap-1 rounded border border-[#3a2224] px-1.5 py-0.5 text-[#c9bcb0] hover:border-[#b58a42]"
                            >
                              {copiedPull === cmd ? (
                                <Check className="h-2.5 w-2.5 text-emerald-400" />
                              ) : (
                                <Copy className="h-2.5 w-2.5" />
                              )}
                              {copiedPull === cmd ? "Copied" : "Copy"}
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onOpenSettings("ai")}
                    className="inline-flex items-center gap-1 rounded border border-[#3a1e20] bg-[#130a0b] px-2.5 py-1 text-[#d1c5be] hover:border-[#c89b54]"
                  >
                    <Settings className="h-3 w-3" />
                    AI Settings
                  </button>
                  {vramLoaded && (
                    <button
                      type="button"
                      onClick={handleUnload}
                      disabled={unloading}
                      className="rounded border border-amber-700/70 bg-amber-950/50 px-2.5 py-1 font-medium text-amber-200 hover:border-amber-500 disabled:opacity-50"
                    >
                      {unloading ? "Unloading…" : "Unload VRAM"}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      onStartFreshChat();
                      markDoneAndClose();
                    }}
                    className="inline-flex items-center gap-1 rounded border border-[#5c4527] bg-[#1e140c] px-2.5 py-1 font-medium text-[#dfba78] hover:border-[#c89b54]"
                  >
                    <MessageSquarePlus className="h-3 w-3" />
                    New Chat
                  </button>
                </div>
              </section>
            </>
          ) : null}
        </div>

        <div className="flex items-center justify-between border-t border-[#2e1718] bg-[#0d0608] px-5 py-2.5">
          <span className="text-[11px] text-[#8f7d77]">Reopen anytime via <strong>Setup</strong>.</span>
          <button
            type="button"
            onClick={markDoneAndClose}
            className="rounded border border-[#b58a42] bg-[#24170c] px-3.5 py-1 text-xs font-semibold text-[#f2d291] hover:border-[#ebd094]"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
