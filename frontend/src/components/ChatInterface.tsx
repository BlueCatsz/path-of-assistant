"use client";

import { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  BookmarkCheck,
  ClipboardPaste,
  ExternalLink,
  Link2,
  Loader2,
  MessageSquare,
  Network,
  PanelLeft,
  Plus,
  Send,
  Shield,
  Sparkles,
  Square,
  Swords,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import {
  AttachedBuildElement,
  CharacterMemory,
  MobalyticsBuild,
  ModelMode,
  SessionSummary,
  SourceCitation,
  SourcesMode,
  createSession,
  deleteSession,
  getSession,
  listSessions,
  parseMobalyticsBuild,
  streamChat,
  updateSession,
} from "@/lib/api";
import BuildMemoryModal from "./BuildMemoryModal";
import EquipmentPaperdoll from "./EquipmentPaperdoll";
import ItemPasteModal from "./ItemPasteModal";
import MarkdownRenderer from "./MarkdownRenderer";
import { DRAG_MIME } from "./MobalyticsPanel";
import PassiveTreeCanvas from "./PassiveTreeCanvas";
import SkillsGrid from "./SkillsGrid";

interface UIMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  statuses?: string[];
  sources?: SourceCitation[];
  isStreaming?: boolean;
  error?: string;
}

type WorkspaceTab = "equipment" | "skills" | "tree";

const EMPTY_MEMORY: CharacterMemory = {
  class_name: "",
  ascendancy: "",
  level_or_stage: "",
  main_skills: [],
  equipped_items: [],
  passive_nodes: [],
  notes: "",
};

const MODE_LABELS: Record<ModelMode, string> = {
  auto: "Oto",
  fast: "Hızlı",
  deep: "Derin",
};

function domainBadgeClass(domain: string): string {
  if (domain.includes("mobalytics")) {
    return "border-[#6b2f5c]/50 bg-[#23101f] text-[#e0a8d4]";
  }
  if (domain.includes("poe2db")) {
    return "border-[#385470]/50 bg-[#101821] text-[#9cc4e4]";
  }
  return "border-[#5c4324]/60 bg-[#19120b] text-[#e2b66d]";
}

function summarizeMemory(mem?: CharacterMemory): string {
  if (!mem) return "";
  const parts: string[] = [];
  if (mem.ascendancy) parts.push(mem.ascendancy);
  else if (mem.class_name) parts.push(mem.class_name);
  const itemCount = mem.equipped_items?.length || 0;
  const nodeCount = mem.passive_nodes?.length || 0;
  if (itemCount > 0) parts.push(`${itemCount} item`);
  if (nodeCount > 0) parts.push(`${nodeCount} node`);
  return parts.join(" • ");
}

export default function ChatInterface() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeTitle, setActiveTitle] = useState("Yeni Build Oturumu");
  const [activeMemory, setActiveMemory] = useState<CharacterMemory>(EMPTY_MEMORY);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  // Main Visual Build Workspace State
  const [mobaUrl, setMobaUrl] = useState("");
  const [mobaLoading, setMobaLoading] = useState(false);
  const [mobaError, setMobaError] = useState<string | null>(null);
  const [loadedBuild, setLoadedBuild] = useState<MobalyticsBuild | null>(null);
  const [activeVariantIdx, setActiveVariantIdx] = useState(0);
  const [workspaceTab, setWorkspaceTab] = useState<WorkspaceTab>("equipment");

  // Compact Right-Side Chat State
  const [messages, setMessages] = useState<UIMessage[]>([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ModelMode>("auto");
  const [sourcesMode, setSourcesMode] = useState<SourcesMode>("wiki_only");
  const [isStreaming, setIsStreaming] = useState(false);
  const [itemModalOpen, setItemModalOpen] = useState(false);
  const [memoryModalOpen, setMemoryModalOpen] = useState(false);
  const [attachedElements, setAttachedElements] = useState<AttachedBuildElement[]>([]);
  const [isDragOver, setIsDragOver] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const list = await listSessions();
        setSessions(list);
        if (list.length > 0) {
          await loadSession(list[0].id);
        }
      } catch {
        // Backend açılış aşamasında olabilir
      }
    })();
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.max(40, el.scrollHeight)}px`;
  }, [input]);

  const loadSession = async (sid: string) => {
    if (isStreaming) handleStop();
    try {
      const detail = await getSession(sid);
      setActiveSessionId(detail.id);
      setActiveTitle(detail.title);
      setActiveMemory(detail.character_memory || EMPTY_MEMORY);
      setMessages(
        (detail.messages || []).map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          sources: m.sources || [],
        }))
      );
    } catch {
      // Yoksay
    }
  };

  const handleNewSession = async () => {
    if (isStreaming) handleStop();
    try {
      const created = await createSession("Yeni Build Oturumu");
      setSessions((prev) => [created, ...prev]);
      setActiveSessionId(created.id);
      setActiveTitle(created.title);
      setActiveMemory(created.character_memory || EMPTY_MEMORY);
      setMessages([]);
      setInput("");
    } catch {
      setActiveSessionId(null);
      setActiveTitle("Yeni Build Oturumu");
      setActiveMemory(EMPTY_MEMORY);
      setMessages([]);
    }
  };

  const handleDeleteSession = async (e: React.MouseEvent, sid: string) => {
    e.stopPropagation();
    try {
      await deleteSession(sid);
      const remaining = sessions.filter((s) => s.id !== sid);
      setSessions(remaining);
      if (activeSessionId === sid) {
        if (remaining.length > 0) {
          await loadSession(remaining[0].id);
        } else {
          setActiveSessionId(null);
          setActiveTitle("Yeni Build Oturumu");
          setActiveMemory(EMPTY_MEMORY);
          setMessages([]);
        }
      }
    } catch {
      // Yoksay
    }
  };

  const handleSaveMemory = async (newTitle: string, newMemory: CharacterMemory) => {
    const sid = activeSessionId;
    if (!sid) {
      const created = await createSession(newTitle, newMemory);
      setSessions((prev) => [created, ...prev]);
      setActiveSessionId(created.id);
      setActiveTitle(created.title);
      setActiveMemory(created.character_memory);
      return;
    }
    const updated = await updateSession(sid, {
      title: newTitle,
      character_memory: newMemory,
    });
    setActiveTitle(updated.title);
    setActiveMemory(updated.character_memory);
    setSessions((prev) =>
      prev.map((s) =>
        s.id === updated.id
          ? {
              ...s,
              title: updated.title,
              character_memory: updated.character_memory,
              updated_at: updated.updated_at,
            }
          : s
      )
    );
  };

  const handleLoadMobalytics = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const clean = mobaUrl.trim();
    if (!clean || mobaLoading) return;
    setMobaLoading(true);
    setMobaError(null);
    try {
      const parsed = await parseMobalyticsBuild(clean, activeSessionId);
      setLoadedBuild(parsed);
      setActiveVariantIdx(0);
      setWorkspaceTab("equipment");
    } catch (err) {
      setMobaError(err instanceof Error ? err.message : "Build yüklenemedi.");
    } finally {
      setMobaLoading(false);
    }
  };

  const attachElement = (el: AttachedBuildElement) => {
    setAttachedElements((prev) => {
      if (prev.some((x) => x.kind === el.kind && x.name === el.name)) return prev;
      return [...prev, el];
    });
    textareaRef.current?.focus();
  };

  const handleDragOver = (e: React.DragEvent) => {
    if (e.dataTransfer.types.includes(DRAG_MIME)) {
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
      if (!isDragOver) setIsDragOver(true);
    }
  };

  const handleDragLeave = () => {
    if (isDragOver) setIsDragOver(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
    const raw = e.dataTransfer.getData(DRAG_MIME);
    if (!raw) return;
    try {
      const el = JSON.parse(raw) as AttachedBuildElement;
      attachElement(el);
    } catch {
      // Yoksay
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    setMessages((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m))
    );
  };

  const sendMessage = async (textOverride?: string) => {
    const rawContent = (textOverride ?? input).trim();
    if ((!rawContent && attachedElements.length === 0) || isStreaming) return;

    const currentAttached = [...attachedElements];
    const attachedNames = currentAttached.map((e) => `${e.name} (${e.subtitle})`).join(", ");
    const content =
      rawContent ||
      `${attachedNames} bu buildde neden kullanılıyor, ne işe yarıyor ve yerine alternatif ne olabilir?`;
    const displayContent =
      currentAttached.length > 0 && rawContent
        ? `[Seçili: ${attachedNames}]\n${rawContent}`
        : content;

    let sid = activeSessionId;
    if (!sid) {
      try {
        const created = await createSession("Yeni Build Oturumu");
        sid = created.id;
        setActiveSessionId(created.id);
        setActiveTitle(created.title);
        setActiveMemory(created.character_memory || EMPTY_MEMORY);
        setSessions((prev) => [created, ...prev]);
      } catch {
        sid = null;
      }
    }

    const userMsg: UIMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: displayContent,
    };
    const assistantId = crypto.randomUUID();
    const assistantPlaceholder: UIMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      statuses: [],
      sources: [],
      isStreaming: true,
    };

    const nextHistory = [...messages, userMsg];
    setMessages([...nextHistory, assistantPlaceholder]);
    setInput("");
    setAttachedElements([]);
    setIsStreaming(true);

    const activeVariant =
      loadedBuild?.variants?.[activeVariantIdx] || loadedBuild?.variants?.[0] || null;
    const loadedBuildContext =
      loadedBuild && activeVariant
        ? {
            title: loadedBuild.title,
            url: loadedBuild.url,
            tags: loadedBuild.tags,
            guide_notes: loadedBuild.guide_notes,
            active_variant_title: activeVariant.title,
            items: activeVariant.items,
            skills: activeVariant.skills,
            passives: activeVariant.passives,
          }
        : null;

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat(
        nextHistory.map((m) => ({ role: m.role, content: m.content })),
        mode,
        sourcesMode,
        (event) => {
          if (event.type === "session_updated") {
            const s = event.session;
            setActiveTitle(s.title);
            setActiveMemory(s.character_memory || EMPTY_MEMORY);
            setSessions((prev) => {
              const others = prev.filter((item) => item.id !== s.id);
              return [s, ...others];
            });
            return;
          }

          setMessages((prev) =>
            prev.map((msg) => {
              if (msg.id !== assistantId) return msg;

              if (event.type === "status") {
                const existing = msg.statuses || [];
                if (existing[existing.length - 1] === event.label) return msg;
                return { ...msg, statuses: [...existing, event.label] };
              }
              if (event.type === "token") {
                return { ...msg, content: msg.content + event.text };
              }
              if (event.type === "citations") {
                return { ...msg, sources: event.sources };
              }
              if (event.type === "done") {
                return { ...msg, isStreaming: false };
              }
              if (event.type === "error") {
                return { ...msg, isStreaming: false, error: event.message };
              }
              return msg;
            })
          );
        },
        controller.signal,
        sid,
        currentAttached,
        loadedBuildContext
      );
    } catch (err) {
      if ((err as Error)?.name !== "AbortError") {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantId
              ? {
                  ...msg,
                  isStreaming: false,
                  error:
                    err instanceof Error
                      ? err.message
                      : "Sunucu bağlantısı kurulamadı.",
                }
              : msg
          )
        );
      }
    } finally {
      setIsStreaming(false);
      abortRef.current = null;
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const handleInsertItem = (rawItemText: string) => {
    setInput((prev) =>
      prev.trim()
        ? `${prev.trim()}\n\n${rawItemText}`
        : `Path of Exile 2 item'ım aşağıda. Bunu build hafızama kaydet ve yüklü build ile karşılaştır:\n\n${rawItemText}`
    );
  };

  const memSummary = summarizeMemory(activeMemory);
  const activeVariant =
    loadedBuild?.variants?.[activeVariantIdx] || loadedBuild?.variants?.[0] || null;

  return (
    <div className="vaal-bg flex h-screen overflow-hidden">
      {/* Açılır/Kapanır Sol Oturum Menüsü */}
      {sidebarOpen && (
        <aside className="flex w-56 shrink-0 flex-col border-r border-[#2c1517] bg-[#080506]/95">
          <div className="flex items-center justify-between border-b border-[#2c1517] px-3 py-3">
            <span className="font-display text-xs font-semibold tracking-wider text-[#e2b66d]">
              OTURUMLAR
            </span>
            <button
              onClick={handleNewSession}
              className="inline-flex items-center gap-1 rounded border border-[#4a2023] bg-[#1a0d0f] px-2 py-1 text-xs font-medium text-[#f0e5d8] hover:border-[#8f2929]"
            >
              <Plus className="h-3.5 w-3.5" />
              Yeni
            </button>
          </div>
          <div className="flex-1 space-y-1 overflow-y-auto p-2">
            {sessions.map((s) => {
              const isActive = s.id === activeSessionId;
              const badge = summarizeMemory(s.character_memory);
              return (
                <div
                  key={s.id}
                  onClick={() => loadSession(s.id)}
                  className={`group flex cursor-pointer items-start justify-between gap-2 rounded-md border px-2.5 py-2 transition ${
                    isActive
                      ? "border-[#6e2428] bg-[#1b0c0e] text-[#f5e7d3]"
                      : "border-transparent text-[#b8a5a6] hover:border-[#2e1618] hover:bg-[#12090a]"
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <MessageSquare className="h-3.5 w-3.5 shrink-0 text-[#c89b54]" />
                      <span className="truncate text-xs font-medium">{s.title}</span>
                    </div>
                    {badge && (
                      <div className="mt-1 truncate pl-5 text-[10px] text-[#9c8284]">{badge}</div>
                    )}
                  </div>
                  <button
                    onClick={(e) => handleDeleteSession(e, s.id)}
                    className="rounded p-1 text-[#786062] opacity-0 hover:bg-[#2a0f12] hover:text-[#f2a7a7] group-hover:opacity-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        </aside>
      )}

      {/* ANA GÖRSEL BUILD ALANI (Sol / Orta — Geniş) */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Üst Bar + Mobalytics Link Girişi */}
        <header className="border-b border-[#2c1517] bg-[#090607]/90 px-4 py-2.5 backdrop-blur-md">
          <div className="flex flex-wrap items-center gap-3">
            <button
              onClick={() => setSidebarOpen((v) => !v)}
              className="rounded border border-[#3a1c1e] bg-[#130a0b] p-1.5 text-[#cfc3bc] hover:border-[#7a282c]"
              title="Kayıtlı oturumları aç/kapat"
            >
              <PanelLeft className="h-4 w-4" />
            </button>

            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-sm border border-[#8f2929] bg-[#1b0b0c] font-display text-xs font-bold text-[#e05252]">
                II
              </div>
              <span className="hidden font-display text-sm font-semibold text-[#f0e5d8] md:inline">
                PoE 2 Oracle
              </span>
            </div>

            {/* Mobalytics Build URL Bar */}
            <form onSubmit={handleLoadMobalytics} className="flex min-w-[240px] flex-1 items-center gap-2">
              <div className="relative flex-1">
                <Link2 className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[#7f6365]" />
                <input
                  value={mobaUrl}
                  onChange={(e) => setMobaUrl(e.target.value)}
                  placeholder="Mobalytics PoE 2 build linki yapıştır (https://mobalytics.gg/poe-2/builds/...)"
                  className="w-full rounded border border-[#3a1c1e] bg-[#0e0809] py-1.5 pl-8 pr-3 text-xs text-[#f0e5d8] placeholder:text-[#664f51] focus:border-[#8f2929] focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={mobaLoading || !mobaUrl.trim()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded bg-gradient-to-r from-[#8f2424] to-[#b53333] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:brightness-110 disabled:opacity-40"
              >
                {mobaLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "Buildi Yükle"}
              </button>
            </form>

            {/* Build Hafızası */}
            <button
              onClick={() => setMemoryModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded border border-[#5c4324]/70 bg-[#18110a] px-2.5 py-1.5 text-xs font-medium text-[#e2b66d] hover:border-[#c89b54]"
            >
              <BookmarkCheck className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">
                {memSummary ? `Hafıza: ${memSummary}` : "Build Hafızası"}
              </span>
            </button>
          </div>

          {mobaError && (
            <div className="mt-2 rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-1.5 text-xs text-[#f2a7a7]">
              {mobaError}
            </div>
          )}
        </header>

        {/* Varyant & Görünüm Sekmeleri (Ekipman / Skiller / Pasif Ağacı) */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#2c1517] bg-[#0c0709]/85 px-4 py-2">
          <div className="flex items-center gap-1.5">
            <button
              onClick={() => setWorkspaceTab("equipment")}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium transition ${
                workspaceTab === "equipment"
                  ? "border border-[#7a5828] bg-[#1e130b] text-[#f3dca4]"
                  : "text-[#9c8284] hover:text-[#f0e5d8]"
              }`}
            >
              <Shield className="h-3.5 w-3.5" />
              Ekipman {activeVariant ? `(${activeVariant.items.length})` : ""}
            </button>
            <button
              onClick={() => setWorkspaceTab("skills")}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium transition ${
                workspaceTab === "skills"
                  ? "border border-[#7a5828] bg-[#1e130b] text-[#f3dca4]"
                  : "text-[#9c8284] hover:text-[#f0e5d8]"
              }`}
            >
              <Swords className="h-3.5 w-3.5" />
              Skiller {activeVariant ? `(${activeVariant.skills.length})` : ""}
            </button>
            <button
              onClick={() => setWorkspaceTab("tree")}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium transition ${
                workspaceTab === "tree"
                  ? "border border-[#7a5828] bg-[#1e130b] text-[#f3dca4]"
                  : "text-[#9c8284] hover:text-[#f0e5d8]"
              }`}
            >
              <Network className="h-3.5 w-3.5" />
              Pasif Ağacı
            </button>
          </div>

          {/* Yüklü Build Adı & Varyant Seçici */}
          {loadedBuild && (
            <div className="flex flex-wrap items-center gap-2">
              {loadedBuild.variants.length > 1 && (
                <div className="flex items-center gap-1">
                  {loadedBuild.variants.map((v, idx) => (
                    <button
                      key={v.id}
                      onClick={() => setActiveVariantIdx(idx)}
                      className={`rounded border px-2 py-1 text-[11px] transition ${
                        idx === activeVariantIdx
                          ? "border-[#e2b66d] bg-[#24170c] font-semibold text-[#f3dca4]"
                          : "border-[#2c1517] bg-[#11090a] text-[#9c8284] hover:text-[#dfd8cf]"
                      }`}
                    >
                      {v.title}
                    </button>
                  ))}
                </div>
              )}
              <a
                href={loadedBuild.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded border border-[#3a1c1e] bg-[#140a0b] px-2 py-1 text-[11px] text-[#e2b66d] hover:border-[#8f2929]"
              >
                <span className="max-w-[160px] truncate">{loadedBuild.title}</span>
                <ExternalLink className="h-3 w-3 shrink-0" />
              </a>
            </div>
          )}
        </div>

        {/* Görsel Build Sahnesi */}
        <div className="flex-1 overflow-y-auto px-4 py-3">
          {workspaceTab === "tree" ? (
            <PassiveTreeCanvas
              selectedIds={activeVariant?.passives?.selected_ids || []}
              onSelectElement={attachElement}
            />
          ) : !loadedBuild || !activeVariant ? (
            <div className="flex h-full flex-col items-center justify-center text-center">
              <div className="mb-3 flex h-14 w-14 items-center justify-center rounded-full border border-[#5a2428] bg-[#140a0b] text-[#e2b66d]">
                <Sparkles className="h-6 w-6" />
              </div>
              <h2 className="font-display text-xl font-semibold text-[#f3e8dc]">
                Mobalytics Build Linkini Yukarıya Yapıştır
              </h2>
              <p className="mt-2 max-w-md text-xs leading-relaxed text-[#9c8284]">
                Build yüklendiğinde tüm <strong className="text-[#e2b66d]">Ekipman slotları</strong>{" "}
                gerçek PoE 2 görselleriyle, <strong className="text-[#e2b66d]">Skill &amp; Support Gemleri</strong>{" "}
                ve <strong className="text-[#e2b66d]">İnteraktif Pasif Ağacı</strong> burada açılır.
                Herhangi bir item/skill&apos;i sağdaki sohbete sürükleyip rolünü sorabilirsin.
              </p>
              <button
                onClick={() => setWorkspaceTab("tree")}
                className="mt-4 inline-flex items-center gap-1.5 rounded border border-[#5c4324] bg-[#18110a] px-3.5 py-2 text-xs font-medium text-[#e2b66d] hover:border-[#e2b66d]"
              >
                <Network className="h-4 w-4" />
                Şimdiden PoE 2 Pasif Ağacı Haritasını İncele
              </button>
            </div>
          ) : workspaceTab === "equipment" ? (
            <EquipmentPaperdoll
              items={activeVariant.items}
              onSelectElement={attachElement}
            />
          ) : (
            <SkillsGrid
              skills={activeVariant.skills}
              gemRequirements={activeVariant.gem_requirements}
              onSelectElement={attachElement}
            />
          )}
        </div>
      </div>

      {/* SAĞ KOMPAKT SOHBET PANELİ (Drag & Drop Hedefi) */}
      <aside
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`flex w-[370px] shrink-0 flex-col border-l bg-[#090607]/95 transition xl:w-[420px] ${
          isDragOver ? "border-l-2 border-[#e2b66d] bg-[#140a0c]" : "border-[#2c1517]"
        }`}
      >
        {/* Kompakt Chat Başlığı */}
        <div className="flex items-center justify-between gap-2 border-b border-[#2c1517] px-3.5 py-2.5">
          <div className="flex items-center gap-2">
            <span className="font-display text-xs font-semibold tracking-wider text-[#e2b66d]">
              NEON ASİSTAN
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <div className="flex items-center rounded border border-[#3a1c1e] bg-[#0e0809] p-0.5 text-[11px]">
              <button
                onClick={() => setSourcesMode("wiki_only")}
                className={`rounded px-2 py-0.5 ${
                  sourcesMode === "wiki_only"
                    ? "bg-[#261113] font-medium text-[#e8b878]"
                    : "text-[#8c6e70]"
                }`}
              >
                Wiki
              </button>
              <button
                onClick={() => setSourcesMode("full")}
                className={`rounded px-2 py-0.5 ${
                  sourcesMode === "full"
                    ? "bg-[#5c1919]/65 font-medium text-[#f5d8d8]"
                    : "text-[#8c6e70]"
                }`}
              >
                + Moba
              </button>
            </div>
            <div className="flex items-center rounded border border-[#3a1c1e] bg-[#0e0809] p-0.5 text-[11px]">
              {(["auto", "fast", "deep"] as ModelMode[]).map((m) => (
                <button
                  key={m}
                  onClick={() => setMode(m)}
                  className={`rounded px-2 py-0.5 ${
                    mode === m
                      ? "bg-[#5c1919]/60 font-medium text-[#f3d4d4]"
                      : "text-[#8c6e70]"
                  }`}
                >
                  {m === "fast" && <Zap className="mr-0.5 inline h-2.5 w-2.5" />}
                  {MODE_LABELS[m]}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Mesaj Listesi */}
        <div className="flex-1 space-y-4 overflow-y-auto px-3.5 py-4">
          {messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center px-3 text-center text-xs text-[#9c8284]">
              <p className="leading-relaxed">
                Soldaki buildden herhangi bir <strong className="text-[#e2b66d]">item</strong>,{" "}
                <strong className="text-[#e2b66d]">skill</strong> veya{" "}
                <strong className="text-[#e2b66d]">pasif node</strong>&apos;u buraya sürükle ya da tıkla;{" "}
                <em>&ldquo;bu neden burda, ne işe yarıyor?&rdquo;</em> diye sor!
              </p>
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
              >
                {msg.role === "user" ? (
                  <div className="max-w-[92%] rounded-lg border border-[#4a1f22] bg-[#160c0d] px-3 py-2 text-xs leading-relaxed text-[#efe5dc]">
                    <div className="whitespace-pre-wrap">{msg.content}</div>
                  </div>
                ) : (
                  <div className="w-full border-l-2 border-[#9e2b2b] pl-3">
                    {msg.statuses && msg.statuses.length > 0 && (
                      <div className="mb-2 space-y-1">
                        {msg.statuses.map((st, idx) => {
                          const isLatest = msg.isStreaming && idx === msg.statuses!.length - 1;
                          return (
                            <div
                              key={`${st}-${idx}`}
                              className="flex items-center gap-1.5 text-[11px] text-[#9e8688]"
                            >
                              {isLatest ? (
                                <Loader2 className="h-3 w-3 animate-spin text-[#e05252]" />
                              ) : (
                                <BookOpen className="h-3 w-3 text-[#c89b54]" />
                              )}
                              <span className="truncate">{st}</span>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {msg.content ? (
                      <MarkdownRenderer content={msg.content} />
                    ) : msg.isStreaming ? (
                      <div className="flex items-center gap-2 text-xs text-[#9e8688]">
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-[#e05252]" />
                        <span>İnceleniyor...</span>
                      </div>
                    ) : null}

                    {msg.error && (
                      <div className="mt-2 rounded border border-[#8f2929]/60 bg-[#240d0f] px-2.5 py-1.5 text-xs text-[#f2a7a7]">
                        {msg.error}
                      </div>
                    )}

                    {msg.sources && msg.sources.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-1 border-t border-[#261315] pt-2">
                        {msg.sources.map((src) => (
                          <a
                            key={src.url}
                            href={src.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] ${domainBadgeClass(
                              src.domain
                            )}`}
                          >
                            <span className="max-w-[140px] truncate">{src.title}</span>
                            <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                          </a>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))
          )}
          <div ref={bottomRef} />
        </div>

        {/* Kompakt Yüzen Mesaj Kutusu */}
        <div className="p-3 pt-1">
          <div
            className={`rounded-lg border p-2 transition ${
              isDragOver
                ? "border-2 border-dashed border-[#e2b66d] bg-[#1e1012]"
                : "border-[#4a2023] bg-[#0f090a] focus-within:border-[#8f2929]"
            }`}
          >
            {isDragOver && (
              <div className="mb-2 rounded border border-[#e2b66d]/40 bg-[#23150b] px-2 py-1 text-center text-[11px] font-medium text-[#f3dca4]">
                Buraya bırak — Neon analiz etsin!
              </div>
            )}

            {attachedElements.length > 0 && (
              <div className="mb-2 flex flex-wrap gap-1.5">
                {attachedElements.map((el) => (
                  <div
                    key={`${el.kind}-${el.name}`}
                    className="inline-flex items-center gap-1.5 rounded border border-[#7a5828]/70 bg-[#1a110a] py-0.5 pl-1 pr-1.5 text-[11px] text-[#f3dca4]"
                  >
                    {el.icon_url && (
                      <img
                        src={el.icon_url}
                        alt={el.name}
                        className="h-5 w-5 rounded border border-[#3a1c1e] bg-[#080506] object-contain"
                      />
                    )}
                    <span className="max-w-[130px] truncate font-medium">{el.name}</span>
                    <button
                      type="button"
                      onClick={() =>
                        setAttachedElements((prev) =>
                          prev.filter((x) => !(x.kind === el.kind && x.name === el.name))
                        )
                      }
                      className="text-[#a88e68] hover:text-white"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div className="flex items-end gap-1.5">
              <button
                type="button"
                onClick={() => setItemModalOpen(true)}
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded border border-[#4a2023] bg-[#1b0e10] text-[#e2b66d] hover:border-[#8f2929]"
                title="Ctrl+C ile PoE 2 item yapıştır"
              >
                <ClipboardPaste className="h-4 w-4" />
              </button>

              <textarea
                ref={textareaRef}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                rows={1}
                placeholder={
                  attachedElements.length > 0
                    ? "Bu neden burda, ne işe yarıyor? (veya direkt Gönder)"
                    : "Soru sor veya soldan item sürükle..."
                }
                className="min-h-[36px] flex-1 resize-none overflow-hidden bg-transparent px-1.5 py-2 text-xs leading-5 text-[#f0e5d8] placeholder:text-[#7f6365] focus:outline-none"
              />

              {isStreaming ? (
                <button
                  type="button"
                  onClick={handleStop}
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded border border-[#9e2b2b] bg-[#2c1113] text-[#f5d4d4]"
                  title="Durdur"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => sendMessage()}
                  disabled={!input.trim() && attachedElements.length === 0}
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded bg-gradient-to-r from-[#8f2424] to-[#b53333] text-white shadow-[0_0_12px_rgba(181,51,51,0.35)] hover:brightness-110 disabled:opacity-40"
                  title="Gönder"
                >
                  <Send className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        </div>
      </aside>

      <ItemPasteModal
        isOpen={itemModalOpen}
        onClose={() => setItemModalOpen(false)}
        onInsert={handleInsertItem}
      />

      <BuildMemoryModal
        isOpen={memoryModalOpen}
        sessionTitle={activeTitle}
        memory={activeMemory}
        onClose={() => setMemoryModalOpen(false)}
        onSave={handleSaveMemory}
      />
    </div>
  );
}
