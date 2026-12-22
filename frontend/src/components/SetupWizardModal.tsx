"use client";

import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  FileCode2,
  FolderCheck,
  ListChecks,
  Loader2,
  MapPin,
  MessageSquarePlus,
  RefreshCw,
  ScrollText,
  Settings,
  Upload,
} from "lucide-react";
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
import { LocalGpuMemory, LocalModelList } from "./LocalModels";
import ModalFrame from "./ModalFrame";

const DONE_KEY = "poa_onboarding_done";

/** Whether to open the window by itself: only until it was closed once. */
export function setupNeverSeen(): boolean {
  try {
    return !window.localStorage.getItem(DONE_KEY);
  } catch {
    return false;
  }
}

function rememberSetupSeen(): void {
  try {
    window.localStorage.setItem(DONE_KEY, "1");
  } catch {
    // Without storage the window opens again next time
  }
}

const BUTTON =
  "inline-flex shrink-0 items-center gap-1 rounded border border-[#3a1e20] bg-[#130a0b] px-2.5 py-1 text-[#d1c5be] hover:border-[#c89b54] disabled:opacity-50";
const MAIN_BUTTON =
  "inline-flex shrink-0 items-center gap-1.5 rounded border border-[#b58a42] bg-[#24170c] px-2.5 py-1 font-semibold text-[#f2d291] hover:border-[#ebd094] disabled:opacity-50";
const FIELD = "min-w-0 flex-1 rounded border border-[#3a1e20] bg-[#0e0708] px-2 py-1 text-xs text-[#e8dcd5] placeholder-[#6f5d57]";

const BADGES = {
  good: "bg-emerald-950/70 text-emerald-300",
  warn: "bg-amber-950/70 text-amber-300",
  bad: "bg-red-950/70 text-red-300",
  neutral: "bg-zinc-900 text-zinc-400",
};

interface SectionProps {
  icon: ReactNode;
  title: string;
  badge: string;
  tone: keyof typeof BADGES;
  note?: string;
  children?: ReactNode;
}

function Section({ icon, title, badge, tone, note, children }: SectionProps) {
  return (
    <section className="space-y-2 rounded-lg border border-[#321a1c] bg-[#160b0d] p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 font-semibold text-[#f3e9dc]">
          <span className={`[&>svg]:h-4 [&>svg]:w-4 ${tone === "good" ? "text-emerald-400" : "text-[#dfba78]"}`}>{icon}</span>
          {title}
        </h3>
        <span className={`rounded px-2 py-0.5 text-[10px] font-semibold ${BADGES[tone]}`}>{badge}</span>
      </div>
      {note && <p className="break-words text-[11px] text-[#9c8985]">{note}</p>}
      {children}
    </section>
  );
}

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
  const [busy, setBusy] = useState<"build" | "link" | "file" | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pickedBuild, setPickedBuild] = useState("");
  const [link, setLink] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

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
  const close = () => {
    rememberSetupSeen();
    props.onClose();
  };

  /** Runs one step, shows the text it returns or why it failed, and checks everything again. */
  const run = async (step: NonNullable<typeof busy>, failure: MessageKey, action: () => Promise<string>) => {
    setBusy(step);
    setError("");
    setNotice("");
    try {
      setNotice(await action());
      recheck();
    } catch (err) {
      setError(errorText(failure, err));
    } finally {
      setBusy(null);
    }
  };

  const builds = status?.pob2.builds ?? [];
  const chosenBuild = builds.some((b) => b.path === pickedBuild) ? pickedBuild : builds[0]?.path ?? "";
  const loadBuild = () =>
    run("build", "err.refresh", async () => {
      const build = await syncLocalPoB2Build(sessionId, chosenBuild || null);
      onBuildLoaded(build);
      return t("setup.loaded", { title: build.title });
    });

  const importLink = (e: FormEvent) => {
    e.preventDefault();
    void run("link", "err.import", async () => {
      const build = await onImport(link);
      setLink("");
      return t("setup.loaded", { title: build.title });
    });
  };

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

  const step = (name: typeof busy, icon: ReactNode) =>
    busy === name ? <Loader2 className="h-3 w-3 animate-spin" /> : icon;

  const buildSection = ({ session, pob2 }: SetupStatus) => {
    const found = pob2.found && pob2.builds_count > 0;
    return (
      <Section
        icon={<FolderCheck />}
        title={t("setup.build")}
        tone={session.has_build ? "good" : found ? "warn" : "bad"}
        badge={
          session.has_build
            ? t("overlay.level", { n: session.build_level ?? "?" })
            : found
            ? t("setup.builds_found", { n: pob2.builds_count })
            : t("setup.missing")
        }
        note={session.has_build ? session.build_title : pob2.found ? pob2.install_dir : t("setup.no_pob2")}
      >
        {builds.length > 0 && (
          <div className="flex items-center gap-2">
            <select
              value={chosenBuild}
              onChange={(e) => setPickedBuild(e.target.value)}
              aria-label={t("setup.build")}
              className={FIELD}
            >
              {builds.map((b, i) => (
                <option key={b.path} value={b.path}>
                  {i === 0 ? t("setup.newest", { name: b.name }) : b.name}
                </option>
              ))}
            </select>
            <button type="button" onClick={() => void loadBuild()} disabled={busy !== null} className={MAIN_BUTTON}>
              {step("build", <RefreshCw className="h-3 w-3" />)}
              {t("setup.load")}
            </button>
          </div>
        )}
      </Section>
    );
  };

  const logSection = ({ client_log: log, session }: SetupStatus) => {
    const area = [log.zone, log.area_level && t("overlay.level", { n: log.area_level })].filter(Boolean).join(" · ");
    return (
      <Section
        icon={<MapPin />}
        title={t("setup.log")}
        tone={log.stale_vs_build ? "warn" : log.found ? "good" : "neutral"}
        badge={t(log.stale_vs_build ? "setup.log_old" : log.found ? "setup.log_found" : "setup.optional")}
        note={log.found ? area : t("setup.no_log")}
      >
        {log.stale_vs_build && (
          <p className="text-[11px] text-amber-200">
            {t("setup.log_stale", { log: log.character_level ?? "?", build: session.build_level ?? "?" })}
          </p>
        )}
      </Section>
    );
  };

  const guideSection = ({ session }: SetupStatus) => (
    <Section
      icon={<ScrollText />}
      title={t("setup.guide")}
      tone={session.has_guide ? "good" : "neutral"}
      badge={session.has_guide ? t("setup.guide_stages", { n: session.guide_stages_count }) : t("setup.optional")}
      note={
        session.has_guide
          ? t("setup.guide_warnings", { name: session.guide_name, n: session.guardrails_count })
          : t("setup.guide_help")
      }
    >
      <form onSubmit={importLink} className="flex flex-wrap items-center gap-2">
        <input
          type="text"
          value={link}
          onChange={(e) => setLink(e.target.value)}
          placeholder={t("setup.guide_link")}
          aria-label={t("setup.guide_link")}
          className={`${FIELD} basis-40`}
        />
        <button type="submit" disabled={busy !== null || !link.trim()} className={BUTTON}>
          {step("link", <FileCode2 className="h-3 w-3" />)}
          {t("nav.import_build")}
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".build,.zip,.json,.html,.htm"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void openGuideFile(file);
          }}
          className="hidden"
        />
        <button type="button" onClick={() => fileInputRef.current?.click()} disabled={busy !== null} className={BUTTON}>
          {step("file", <Upload className="h-3 w-3" />)}
          {t("setup.guide_file")}
        </button>
      </form>
    </Section>
  );

  const aiSection = ({ ai }: SetupStatus) => {
    const local = ai.tier === "local";
    return (
      <Section
        icon={<Cpu />}
        title={t("setup.ai")}
        tone={ai.warning ? "warn" : "good"}
        badge={local ? t("model.local") : "CLI"}
        note={`${ai.provider} · ${ai.active_model || t("model.default")}`}
      >
        {ai.warning && (
          <p className="text-[11px] text-amber-300">
            {ai.warning.code === "unreachable"
              ? t("setup.ai_unreachable", { url: ai.warning.url })
              : t("setup.ai_small", { model: ai.warning.model, better: ai.warning.better })}
          </p>
        )}
        {gpu && (local || gpu.reachable) && <LocalGpuMemory status={gpu} onChange={setGpu} />}
        {local && <LocalModelList />}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={props.onOpenSettings} className={BUTTON}>
            <Settings className="h-3 w-3" />
            {t("setup.ai_settings")}
          </button>
          <button
            type="button"
            onClick={() => {
              props.onStartFreshChat();
              close();
            }}
            className={BUTTON}
          >
            <MessageSquarePlus className="h-3 w-3" />
            {t("nav.new_chat")}
          </button>
        </div>
      </Section>
    );
  };

  return (
    <ModalFrame
      title={t("setup.title")}
      icon={<ListChecks />}
      note={<p>{t("setup.body")}</p>}
      width="max-w-xl"
      onClose={close}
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
            {buildSection(status)}
            {logSection(status)}
            {guideSection(status)}
            {aiSection(status)}
          </>
        ) : (
          checking && <Loader2 className="mx-auto my-8 h-4 w-4 animate-spin text-[#dfba78]" />
        )}
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-[#2a1618] px-5 py-2.5 text-xs">
        <span className="text-[11px] text-[#8f7d77]">{t("setup.reopen")}</span>
        <button type="button" onClick={close} className={MAIN_BUTTON}>
          {t("toolbar.budget_done")}
        </button>
      </div>
    </ModalFrame>
  );
}
