"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ListChecks, Loader2, RefreshCw } from "lucide-react";
import {
  type MobalyticsBuild,
  type SetupStatus,
  getSetupStatus,
  parseMobalyticsHtml,
  syncLocalPoB2Build,
  uploadBuildGuide,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { type LocalLlmStatus, getLocalLlmStatus } from "@/lib/settings";
import { type MessageKey, errorText } from "@/lib/translate";
import ModalFrame from "./ModalFrame";
import { AiSection, BuildSection, GuideSection, LogSection, MAIN_BUTTON, type SetupStep } from "./SetupSections";

interface SetupWizardModalProps {
  sessionId: string | null;
  onClose: () => void;
  onBuildLoaded: (build: MobalyticsBuild) => void;
  onGuideAdded: () => void;
  /** Loads a build from a link or share code and shows it; throws when that fails */
  onImport: (source: string) => Promise<MobalyticsBuild>;
  onOpenSettings: () => void;
  onStartFreshChat: () => void;
}

/** What the app needs to answer well, and whether it is there: PoB2, the game log, a guide, the AI. */
export default function SetupWizardModal(props: SetupWizardModalProps) {
  const { sessionId, onBuildLoaded, onImport } = props;
  const { t } = useI18n();
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [gpu, setGpu] = useState<LocalLlmStatus | null>(null);
  const [checking, setChecking] = useState(true);
  const [checks, setChecks] = useState(0);
  const [busy, setBusy] = useState<SetupStep | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let current = true;
    setChecking(true);
    Promise.all([getSetupStatus(sessionId), getLocalLlmStatus().catch(() => null)])
      .then(([next, memory]) => {
        if (!current) return;
        setStatus(next);
        setGpu(memory);
      })
      .catch((err) => current && setError(errorText("err.setup", err)))
      .finally(() => current && setChecking(false));
    return () => {
      current = false;
    };
  }, [sessionId, checks]);

  const recheck = () => setChecks((n) => n + 1);

  /** Runs one step, shows the text it returns or why it failed, and checks everything again. True when it worked. */
  const run = async (step: SetupStep, failure: MessageKey, action: () => Promise<string>) => {
    setBusy(step);
    setError("");
    setNotice("");
    try {
      setNotice(await action());
      recheck();
      return true;
    } catch (err) {
      setError(errorText(failure, err));
      return false;
    } finally {
      setBusy(null);
    }
  };

  const loadBuild = (path: string) =>
    run("build", "err.refresh", async () => {
      const build = await syncLocalPoB2Build(sessionId, path || null);
      onBuildLoaded(build);
      return t("setup.loaded", { title: build.title });
    });

  const importLink = (link: string) =>
    run("link", "err.import", async () => t("setup.loaded", { title: (await onImport(link)).title }));

  const openGuideFile = (file: File) =>
    run("file", "err.guide", async () => {
      if (/\.html?$/i.test(file.name)) {
        const build = await parseMobalyticsHtml(await file.text(), file.name, sessionId);
        onBuildLoaded(build);
        return t("setup.loaded", { title: build.title });
      }
      if (!sessionId) throw new Error(t("setup.guide_needs_build"));
      await uploadBuildGuide(sessionId, file);
      props.onGuideAdded();
      return t("setup.guide_added");
    });

  return (
    <ModalFrame
      title={t("setup.title")}
      icon={<ListChecks />}
      note={<p>{t("setup.body")}</p>}
      width="max-w-xl"
      onClose={props.onClose}
      actions={
        <button
          type="button"
          onClick={recheck}
          disabled={checking}
          title={t("setup.refresh")}
          aria-label={t("setup.refresh")}
          className="rounded p-1.5 text-[#9c8985] transition hover:bg-[#1d1012] hover:text-[#f3e9dc] disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${checking ? "animate-spin" : ""}`} />
        </button>
      }
    >
      <div className="flex-1 space-y-2.5 overflow-y-auto px-5 py-3.5 text-xs text-[#e8dcd5]" aria-live="polite">
        {error && (
          <p className="flex items-center gap-2 rounded border border-red-800/70 bg-red-950/50 px-3 py-1.5 text-red-200">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            {error}
          </p>
        )}
        {notice && (
          <p className="flex items-center gap-2 rounded border border-emerald-700/70 bg-emerald-950/40 px-3 py-1.5 text-emerald-200">
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            {notice}
          </p>
        )}
        {status ? (
          <>
            <BuildSection status={status} busy={busy} onLoad={loadBuild} />
            <LogSection status={status} />
            <GuideSection status={status} busy={busy} onLink={importLink} onFile={openGuideFile} />
            <AiSection
              status={status}
              gpu={gpu}
              onGpuChange={setGpu}
              onOpenSettings={props.onOpenSettings}
              onNewChat={() => {
                props.onStartFreshChat();
                props.onClose();
              }}
            />
          </>
        ) : (
          checking && <Loader2 className="mx-auto my-8 h-4 w-4 animate-spin text-[#dfba78]" />
        )}
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-[#2a1618] px-5 py-2.5 text-xs">
        <span className="text-[11px] text-[#8f7d77]">{t("setup.reopen")}</span>
        <button type="button" onClick={props.onClose} className={MAIN_BUTTON}>
          {t("toolbar.budget_done")}
        </button>
      </div>
    </ModalFrame>
  );
}
