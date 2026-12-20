"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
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
  syncLocalPoB2Build,
  uploadBuildGuide,
} from "@/lib/api";

export const ONBOARDING_STORAGE_KEY = "poa_onboarding_done";

interface SetupWizardModalProps {
  isOpen: boolean;
  sessionId: string | null;
  onClose: () => void;
  onBuildSynced: (build: MobalyticsBuild) => void;
  onImportUrlOrCode: (source: string) => Promise<boolean>;
  onOpenSettings: () => void;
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
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [selectedBuildPath, setSelectedBuildPath] = useState<string>("");
  const [syncing, setSyncing] = useState(false);
  const [guideUrl, setGuideUrl] = useState("");
  const [importingGuide, setImportingGuide] = useState(false);
  const [uploadingGuide, setUploadingGuide] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const refreshStatus = useCallback(async (sid: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const next = await getSetupStatus(sid);
      setStatus(next);
      if (next.pob2.builds.length > 0) {
        setSelectedBuildPath((prev) =>
          prev && next.pob2.builds.some((b) => b.path === prev) ? prev : next.pob2.builds[0].path
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not check local setup status.");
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
      // ignore storage errors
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
      setNotice(`Synced ${parsed.title} with full stats, gear, skills, and passive tree.`);
      await refreshStatus(parsed.session?.id || sessionId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to sync PoB2 build.");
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
      const ok = await onImportUrlOrCode(value);
      if (ok) {
        setGuideUrl("");
        setNotice("Imported full build context (all variants, skills, gear, passives, and notes).");
        await refreshStatus(sessionId);
      }
    } finally {
      setImportingGuide(false);
    }
  };

  const handleUploadGuideFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!sessionId) {
      setError("Sync or import your PoB2 character in Step 1 before attaching a guide file.");
      return;
    }
    setUploadingGuide(true);
    setError(null);
    setNotice(null);
    try {
      const guide = await uploadBuildGuide(sessionId, file);
      setNotice(
        guide
          ? `Attached guide "${guide.name}" (${guide.stages.length} stage${guide.stages.length === 1 ? "" : "s"}).`
          : "Guide file uploaded."
      );
      await refreshStatus(sessionId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read that guide file.");
    } finally {
      setUploadingGuide(false);
    }
  };

  const isLocal = status?.ai.tier === "local";
  const pobOk = Boolean(status?.pob2.found && status?.pob2.builds_count > 0);
  const buildLoaded = Boolean(status?.session.has_build);
  const logOk = Boolean(status?.client_log.found);
  const guideLoaded = Boolean(status?.session.has_guide);
  const aiOk = Boolean(status?.ai.active_model && !status?.ai.warning);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Setup & Onboarding Checklist"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
    >
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-[#4a2626] bg-[#11080a] text-[#e8dcd5] shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between border-b border-[#2e1718] px-5 py-4">
          <div>
            <h2 className="font-display text-lg font-semibold text-[#dfba78]">
              Path of Assistant — Setup Checklist
            </h2>
            <p className="mt-0.5 text-xs text-[#a89690]">
              Verify local files, sync your full PoB2 character, and optionally attach a full build guide so the AI has complete context.
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => refreshStatus(sessionId)}
              disabled={loading}
              className="rounded border border-[#3a1e20] bg-[#180d0f] p-1.5 text-[#c7b5ae] hover:border-[#c89b54] hover:text-[#dfba78] disabled:opacity-50"
              title="Re-check local files and status"
              aria-label="Refresh setup status"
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

        {/* Body */}
        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4 text-xs">
          {error && (
            <div className="flex items-start gap-2 rounded-lg border border-red-800/70 bg-red-950/50 px-3 py-2 text-red-200">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {notice && (
            <div className="flex items-start gap-2 rounded-lg border border-emerald-700/70 bg-emerald-950/40 px-3 py-2 text-emerald-200">
              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{notice}</span>
            </div>
          )}

          {loading && !status ? (
            <div className="flex items-center justify-center gap-2 py-10 text-[#b7a59e]">
              <Loader2 className="h-4 w-4 animate-spin text-[#dfba78]" />
              <span>Checking PoB2 install, saved builds, Client.txt, and AI model…</span>
            </div>
          ) : status ? (
            <>
              {/* Step 1: PoB2 */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <FolderCheck className={`h-4 w-4 ${pobOk && buildLoaded ? "text-emerald-400" : "text-[#dfba78]"}`} />
                    <span>1. Sync Local Path of Building 2</span>
                  </div>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      buildLoaded
                        ? "bg-emerald-950/70 text-emerald-300"
                        : pobOk
                        ? "bg-amber-950/70 text-amber-300"
                        : "bg-red-950/70 text-red-300"
                    }`}
                  >
                    {buildLoaded
                      ? `Loaded: Lv ${status.session.build_level ?? "?"}`
                      : pobOk
                      ? `${status.pob2.builds_count} found`
                      : "Missing"}
                  </span>
                </div>
                <p className="mt-1.5 text-[#a89690]">
                  {status.pob2.found ? (
                    <>
                      PoB2 found at <code className="rounded bg-[#0d0607] px-1 py-0.5 text-[#dfba78]">{status.pob2.install_dir}</code>.
                    </>
                  ) : (
                    <>
                      No local PoB2 install detected yet. Set <code className="rounded bg-[#0d0607] px-1">POB2_INSTALL_DIR</code> or{" "}
                      <code className="rounded bg-[#0d0607] px-1">POB2_BUILDS_DIR</code> in <code className="rounded bg-[#0d0607] px-1">backend/.env</code>, or paste a <code className="rounded bg-[#0d0607] px-1">pobb.in</code> link below.
                    </>
                  )}
                </p>
                {buildLoaded && (
                  <p className="mt-1 text-[#d1c5be]">
                    Active character: <strong>{status.session.build_title}</strong>
                    {status.session.has_pob_xml ? " (full PoB2 XML snapshot attached)" : ""}
                  </p>
                )}
                {status.pob2.builds.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap items-center gap-2">
                    <select
                      value={selectedBuildPath}
                      onChange={(e) => setSelectedBuildPath(e.target.value)}
                      className="min-w-[200px] flex-1 rounded border border-[#3a1e20] bg-[#0e0708] px-2.5 py-1.5 text-xs text-[#e8dcd5]"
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
                      className="inline-flex items-center gap-1.5 rounded border border-[#b58a42] bg-[#24170c] px-3 py-1.5 font-semibold text-[#f2d291] hover:border-[#ebd094] disabled:opacity-60"
                    >
                      {syncing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                      <span>Sync Selected Build</span>
                    </button>
                  </div>
                )}
              </section>

              {/* Step 2: Client.txt */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <MapPin className={`h-4 w-4 ${logOk ? "text-emerald-400" : "text-[#dfba78]"}`} />
                    <span>2. PoE 2 Game Log (Client.txt)</span>
                  </div>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      status.client_log.stale_vs_build
                        ? "bg-amber-950/70 text-amber-300"
                        : logOk
                        ? "bg-emerald-950/70 text-emerald-300"
                        : "bg-zinc-900 text-zinc-400"
                    }`}
                  >
                    {status.client_log.stale_vs_build ? "Stale level" : logOk ? "Connected" : "Not found"}
                  </span>
                </div>
                {logOk ? (
                  <div className="mt-1.5 space-y-1 text-[#a89690]">
                    <p>
                      Path: <code className="break-all rounded bg-[#0d0607] px-1 py-0.5 text-[#d1c5be]">{status.client_log.log_path}</code>
                    </p>
                    <p>
                      Last zone: <strong className="text-[#e8dcd5]">{status.client_log.zone || "unknown"}</strong>
                      {status.client_log.area_level ? ` (area L${status.client_log.area_level})` : ""}
                      {status.client_log.character_level
                        ? ` · last logged level-up: Lv ${status.client_log.character_level}`
                        : ""}
                    </p>
                    {status.client_log.stale_vs_build && (
                      <p className="rounded border border-amber-800/60 bg-amber-950/40 px-2.5 py-1.5 text-amber-200">
                        PoE 2 only writes level-ups to this OS&apos;s Client.txt (not on login), so Lv {status.client_log.character_level} is older than your PoB2 build (Lv {status.session.build_level}). The app now ignores the stale Client.txt level and uses Lv {status.session.build_level} from PoB2.
                      </p>
                    )}
                  </div>
                ) : (
                  <p className="mt-1.5 text-[#a89690]">
                    Optional: set <code className="rounded bg-[#0d0607] px-1">POE2_CLIENT_TXT</code> in <code className="rounded bg-[#0d0607] px-1">backend/.env</code> for live zone tracking.
                  </p>
                )}
              </section>

              {/* Step 3: Optional Full-Context Build Guide */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <ScrollText className={`h-4 w-4 ${guideLoaded ? "text-emerald-400" : "text-[#dfba78]"}`} />
                    <span>3. Target Build Guide (Optional — Full Context)</span>
                  </div>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      guideLoaded ? "bg-emerald-950/70 text-emerald-300" : "bg-zinc-900 text-zinc-400"
                    }`}
                  >
                    {guideLoaded ? `${status.session.guide_stages_count} stages` : "Optional"}
                  </span>
                </div>
                <p className="mt-1.5 text-[#a89690]">
                  Do <strong className="text-[#e8dcd5]">not</strong> just paste a guide link or one section into chat. Import the <strong className="text-[#e8dcd5]">full build</strong> below (Mobalytics URL, <code className="rounded bg-[#0d0607] px-1">pobb.in</code> code, or exported <code className="rounded bg-[#0d0607] px-1">.build</code> / Mobalytics <code className="rounded bg-[#0d0607] px-1">.zip</code>) so all variants, skills, gear, passives, and guardrail drift checks are loaded deterministically.
                </p>
                {guideLoaded && (
                  <p className="mt-1 text-emerald-200">
                    Active guide: <strong>{status.session.guide_name}</strong> ({status.session.guide_stages_count} stages, {status.session.guardrails_count} active guardrail notice{status.session.guardrails_count === 1 ? "" : "s"}).
                  </p>
                )}
                <form onSubmit={handleImportFullUrl} className="mt-2.5 flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={guideUrl}
                    onChange={(e) => setGuideUrl(e.target.value)}
                    placeholder="Paste full Mobalytics URL or pobb.in link…"
                    className="min-w-[200px] flex-1 rounded border border-[#3a1e20] bg-[#0e0708] px-2.5 py-1.5 text-xs text-[#e8dcd5] placeholder-[#6f5d57]"
                  />
                  <button
                    type="submit"
                    disabled={importingGuide || !guideUrl.trim()}
                    className="inline-flex items-center gap-1.5 rounded border border-[#5c4527] bg-[#1e140c] px-3 py-1.5 font-medium text-[#dfba78] hover:border-[#c89b54] disabled:opacity-50"
                  >
                    {importingGuide ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileCode2 className="h-3.5 w-3.5" />}
                    <span>Import Full URL</span>
                  </button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".build,.zip,.json"
                    onChange={handleUploadGuideFile}
                    className="hidden"
                  />
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploadingGuide}
                    className="inline-flex items-center gap-1.5 rounded border border-[#3a1e20] bg-[#130a0b] px-3 py-1.5 font-medium text-[#d1c5be] hover:border-[#c89b54] hover:text-[#dfba78] disabled:opacity-50"
                    title="Attach a .build JSON or Mobalytics .zip guide to the active character for deterministic guardrail checks"
                  >
                    {uploadingGuide ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                    <span>Upload .build / .zip</span>
                  </button>
                </form>
              </section>

              {/* Step 4: AI Model */}
              <section className="rounded-lg border border-[#321a1c] bg-[#160b0d] p-3.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
                    <Cpu className={`h-4 w-4 ${aiOk ? "text-emerald-400" : "text-amber-400"}`} />
                    <span>4. Active AI Model &amp; Context Profile</span>
                  </div>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      isLocal ? "bg-emerald-950/70 text-emerald-300" : "bg-[#261c0a] text-[#f3dca4]"
                    }`}
                  >
                    {isLocal ? "LOCAL / FREE" : "EXTERNAL CLI"}
                  </span>
                </div>
                <p className="mt-1.5 text-[#a89690]">
                  Provider: <strong className="text-[#e8dcd5]">{status.ai.provider}</strong> · Model:{" "}
                  <code className="rounded bg-[#0d0607] px-1 py-0.5 text-[#dfba78]">{status.ai.active_model || "default"}</code> ·
                  Context: <code className="rounded bg-[#0d0607] px-1 py-0.5 text-[#d1c5be]">{status.ai.context_profile}</code>
                </p>
                {status.ai.warning && (
                  <p className="mt-2 rounded border border-amber-800/60 bg-amber-950/40 px-2.5 py-1.5 text-amber-200">
                    {status.ai.warning}
                  </p>
                )}
                {!status.overlay_supported && (
                  <p className="mt-1.5 text-[11px] text-[#8f7d77]">
                    Platform: <strong>{status.platform}</strong> (native Windows in-game overlay is disabled on Linux; use this workspace window alongside PoE 2).
                  </p>
                )}
                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      onOpenSettings();
                    }}
                    className="inline-flex items-center gap-1.5 rounded border border-[#3a1e20] bg-[#130a0b] px-3 py-1.5 text-[#d1c5be] hover:border-[#c89b54] hover:text-[#dfba78]"
                  >
                    <Settings className="h-3.5 w-3.5" />
                    <span>Switch Model / Settings</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      onStartFreshChat();
                      markDoneAndClose();
                    }}
                    className="inline-flex items-center gap-1.5 rounded border border-[#5c4527] bg-[#1e140c] px-3 py-1.5 font-medium text-[#dfba78] hover:border-[#c89b54]"
                    title="Starts a clean chat bound to your current character so old failed messages do not confuse the model"
                  >
                    <MessageSquarePlus className="h-3.5 w-3.5" />
                    <span>Start Fresh Chat</span>
                  </button>
                </div>
              </section>
            </>
          ) : null}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-[#2e1718] bg-[#0d0608] px-5 py-3">
          <span className="text-[11px] text-[#8f7d77]">
            You can reopen this checklist anytime via the <strong>Setup</strong> button in the header.
          </span>
          <button
            type="button"
            onClick={markDoneAndClose}
            className="rounded border border-[#b58a42] bg-[#24170c] px-4 py-1.5 text-xs font-semibold text-[#f2d291] hover:border-[#ebd094]"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}
