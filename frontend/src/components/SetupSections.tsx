"use client";

import { type FormEvent, type ReactNode, useRef, useState } from "react";
import {
  Cpu,
  FileCode2,
  FolderCheck,
  Loader2,
  type LucideIcon,
  MapPin,
  MessageSquarePlus,
  RefreshCw,
  ScrollText,
  Settings,
  Upload,
} from "lucide-react";
import type { SetupStatus } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { LocalLlmStatus } from "@/lib/settings";
import { LocalGpuMemory, LocalModelList } from "./LocalModels";

/** The parts of the Setup window. What they start is run by `SetupWizardModal`, one step at a time. */
export type SetupStep = "build" | "link" | "file";

const BUTTON =
  "inline-flex shrink-0 items-center gap-1 rounded border border-[#3a1e20] bg-[#130a0b] px-2.5 py-1 text-[#d1c5be] hover:border-[#c89b54] disabled:opacity-50";
export const MAIN_BUTTON =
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

/** One thing the app needs, with a badge that says whether it is there. */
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

function StepIcon({ busy, icon: Icon }: { busy: boolean; icon: LucideIcon }) {
  return busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Icon className="h-3 w-3" />;
}

interface BuildSectionProps {
  status: SetupStatus;
  busy: SetupStep | null;
  onLoad: (path: string) => void;
}

export function BuildSection({ status: { session, pob2 }, busy, onLoad }: BuildSectionProps) {
  const { t } = useI18n();
  const [picked, setPicked] = useState("");
  const chosen = pob2.builds.some((b) => b.path === picked) ? picked : pob2.builds[0]?.path ?? "";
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
      {pob2.builds.length > 0 && (
        <div className="flex items-center gap-2">
          <select
            value={chosen}
            onChange={(e) => setPicked(e.target.value)}
            aria-label={t("setup.build")}
            className={FIELD}
          >
            {pob2.builds.map((b, i) => (
              <option key={b.path} value={b.path}>
                {i === 0 ? t("setup.newest", { name: b.name }) : b.name}
              </option>
            ))}
          </select>
          <button type="button" onClick={() => onLoad(chosen)} disabled={busy !== null} className={MAIN_BUTTON}>
            <StepIcon busy={busy === "build"} icon={RefreshCw} />
            {t("setup.load")}
          </button>
        </div>
      )}
    </Section>
  );
}

export function LogSection({ status: { client_log: log, session } }: { status: SetupStatus }) {
  const { t } = useI18n();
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
}

interface GuideSectionProps {
  status: SetupStatus;
  busy: SetupStep | null;
  /** True when the build was loaded */
  onLink: (link: string) => Promise<boolean>;
  onFile: (file: File) => void;
}

export function GuideSection({ status: { session }, busy, onLink, onFile }: GuideSectionProps) {
  const { t } = useI18n();
  const [link, setLink] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const importLink = async (e: FormEvent) => {
    e.preventDefault();
    if (await onLink(link)) setLink("");
  };

  return (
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
          <StepIcon busy={busy === "link"} icon={FileCode2} />
          {t("nav.import_build")}
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".build,.zip,.json,.html,.htm"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) onFile(file);
          }}
          className="hidden"
        />
        <button type="button" onClick={() => fileInputRef.current?.click()} disabled={busy !== null} className={BUTTON}>
          <StepIcon busy={busy === "file"} icon={Upload} />
          {t("setup.guide_file")}
        </button>
      </form>
    </Section>
  );
}

interface AiSectionProps {
  status: SetupStatus;
  gpu: LocalLlmStatus | null;
  onGpuChange: (status: LocalLlmStatus) => void;
  onOpenSettings: () => void;
  onNewChat: () => void;
}

export function AiSection({ status: { ai }, gpu, onGpuChange, onOpenSettings, onNewChat }: AiSectionProps) {
  const { t } = useI18n();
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
      {gpu && (local || gpu.reachable) && <LocalGpuMemory status={gpu} onChange={onGpuChange} />}
      {local && <LocalModelList />}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onOpenSettings} className={BUTTON}>
          <Settings className="h-3 w-3" />
          {t("setup.ai_settings")}
        </button>
        <button type="button" onClick={onNewChat} className={BUTTON}>
          <MessageSquarePlus className="h-3 w-3" />
          {t("nav.new_chat")}
        </button>
      </div>
    </Section>
  );
}
