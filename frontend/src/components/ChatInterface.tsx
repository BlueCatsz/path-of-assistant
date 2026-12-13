"use client";

import { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  BookmarkCheck,
  ClipboardPaste,
  ExternalLink,
  Info,
  Loader2,
  MessageSquare,
  PanelLeft,
  Plus,
  Send,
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
  streamChat,
  updateSession,
} from "@/lib/api";
import BuildMemoryModal from "./BuildMemoryModal";
import ItemPasteModal from "./ItemPasteModal";
import MarkdownRenderer from "./MarkdownRenderer";
import MobalyticsPanel, { DRAG_MIME } from "./MobalyticsPanel";

interface UIMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  statuses?: string[];
  sources?: SourceCitation[];
  isStreaming?: boolean;
  error?: string;
}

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
  const [sidebarOpen, setSidebarOpen] = useState(true);

  const [messages, setMessages] = useState<UIMessage[]>([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ModelMode>("auto");
  const [sourcesMode, setSourcesMode] = useState<SourcesMode>("wiki_only");
  const [isStreaming, setIsStreaming] = useState(false);
  const [itemModalOpen, setItemModalOpen] = useState(false);
  const [memoryModalOpen, setMemoryModalOpen] = useState(false);

  // Mobalytics Visual Build Inspector & Drag-and-Drop state
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [loadedBuild, setLoadedBuild] = useState<MobalyticsBuild | null>(null);
  const [activeVariantIdx, setActiveVariantIdx] = useState(0);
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

  const handleDeleteSession = async (
    e: React.MouseEvent,
    sid: string
  ) => {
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

  const handleSaveMemory = async (
    newTitle: string,
    newMemory: CharacterMemory
  ) => {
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

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    setMessages((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m))
    );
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
      // Ignore malformed drop
    }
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
        : `Path of Exile 2 item'ım aşağıda. Bunu build hafızama kaydet ve buildime nasıl uyduğunu değerlendir:\n\n${rawItemText}`
    );
  };

  const memSummary = summarizeMemory(activeMemory);

  return (
    <div className="vaal-bg flex h-screen overflow-hidden">
      {/* Sol Oturum Menüsü */}
      {sidebarOpen && (
        <aside className="flex w-64 shrink-0 flex-col border-r border-[#2c1517] bg-[#080506]/95">
          <div className="flex items-center justify-between border-b border-[#2c1517] px-3.5 py-3">
            <span className="font-display text-xs font-semibold tracking-wider text-[#e2b66d]">
              BUILD OTURUMLARI
            </span>
            <button
              onClick={handleNewSession}
              className="inline-flex items-center gap-1 rounded border border-[#4a2023] bg-[#1a0d0f] px-2.5 py-1 text-xs font-medium text-[#f0e5d8] transition hover:border-[#8f2929] hover:text-[#e2b66d]"
              title="Yeni build oturumu başlat"
            >
              <Plus className="h-3.5 w-3.5" />
              Yeni
            </button>
          </div>

          <div className="flex-1 space-y-1 overflow-y-auto p-2">
            {sessions.length === 0 ? (
              <div className="px-2.5 py-6 text-center text-xs text-[#786062]">
                Henüz kayıtlı build yok. Mesaj yazdığında ilk kalıcı oturumun otomatik oluşur.
              </div>
            ) : (
              sessions.map((s) => {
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
                        <span className="truncate text-xs font-medium">
                          {s.title}
                        </span>
                      </div>
                      {badge && (
                        <div className="mt-1 truncate pl-5 text-[10px] text-[#9c8284]">
                          {badge}
                        </div>
                      )}
                    </div>
                    <button
                      onClick={(e) => handleDeleteSession(e, s.id)}
                      className="rounded p-1 text-[#786062] opacity-0 transition hover:bg-[#2a0f12] hover:text-[#f2a7a7] group-hover:opacity-100"
                      title="Oturumu sil"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      )}

      {/* Ana Alan */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Üst Bar */}
        <header className="sticky top-0 z-20 border-b border-[#2c1517] bg-[#090607]/85 backdrop-blur-md">
          <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="flex items-center gap-3">
              <button
                onClick={() => setSidebarOpen((v) => !v)}
                className="rounded border border-[#3a1c1e] bg-[#130a0b] p-1.5 text-[#cfc3bc] transition hover:border-[#7a282c] hover:text-[#f0e5d8]"
                title="Oturum menüsünü aç/kapat"
              >
                <PanelLeft className="h-4 w-4" />
              </button>

              <div className="flex h-8 w-8 items-center justify-center rounded-sm border border-[#8f2929] bg-[#1b0b0c] font-display text-xs font-bold text-[#e05252] shadow-[0_0_16px_rgba(179,45,45,0.35)]">
                II
              </div>
              <div>
                <h1 className="font-display text-sm font-semibold tracking-wide text-[#f0e5d8] sm:text-base">
                  PoE 2 Build &amp; Mekanik Rehberi
                </h1>
                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[#a37d7d]">
                  <span>poe2wiki.net</span>
                  {sourcesMode === "full" && (
                    <>
                      <span className="text-[#5a2c30]">•</span>
                      <span className="text-[#d99bc9]">mobalytics.gg</span>
                    </>
                  )}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {/* Mobalytics Build İnceleyici Toggle */}
              <button
                onClick={() => setInspectorOpen((v) => !v)}
                className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1.5 text-xs font-medium transition ${
                  inspectorOpen || loadedBuild
                    ? "border-[#8f2929] bg-[#2a1013] text-[#f5d8d8]"
                    : "border-[#3a1c1e] bg-[#130a0b] text-[#cfc3bc] hover:border-[#7a282c]"
                }`}
                title="Mobalytics build görsel panelini aç/kapat"
              >
                <Swords className="h-3.5 w-3.5 text-[#e2b66d]" />
                <span>{loadedBuild ? "Build Yüklü" : "Build İncele"}</span>
              </button>

              {/* Build Hafızası */}
              <button
                onClick={() => setMemoryModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded border border-[#5c4324]/70 bg-[#18110a] px-2.5 py-1.5 text-xs font-medium text-[#e2b66d] transition hover:border-[#c89b54] hover:text-[#f5d89e]"
                title="Bu oturumda hatırlanan sınıf, item ve pasif node'ları görüntüle veya düzenle"
              >
                <BookmarkCheck className="h-3.5 w-3.5" />
                <span>{memSummary ? `Hafıza: ${memSummary}` : "Build Hafızası"}</span>
              </button>

              {/* Kaynak Modu */}
              <div className="flex items-center rounded border border-[#3a1c1e] bg-[#0e0809] p-0.5 text-xs">
                <button
                  onClick={() => setSourcesMode("wiki_only")}
                  className={`rounded px-2.5 py-1 transition ${
                    sourcesMode === "wiki_only"
                      ? "bg-[#261113] font-medium text-[#e8b878]"
                      : "text-[#8c6e70] hover:text-[#dfd8cf]"
                  }`}
                >
                  Sadece Wiki
                </button>
                <button
                  onClick={() => setSourcesMode("full")}
                  className={`rounded px-2.5 py-1 transition ${
                    sourcesMode === "full"
                      ? "bg-[#5c1919]/65 font-medium text-[#f5d8d8]"
                      : "text-[#8c6e70] hover:text-[#dfd8cf]"
                  }`}
                >
                  + Mobalytics
                </button>
              </div>

              {/* Model Modu */}
              <div className="flex items-center rounded border border-[#3a1c1e] bg-[#0e0809] p-0.5 text-xs">
                {(["auto", "fast", "deep"] as ModelMode[]).map((m) => (
                  <button
                    key={m}
                    onClick={() => setMode(m)}
                    className={`rounded px-2.5 py-1 transition ${
                      mode === m
                        ? "bg-[#5c1919]/60 font-medium text-[#f3d4d4]"
                        : "text-[#8c6e70] hover:text-[#dfd8cf]"
                    }`}
                  >
                    {m === "fast" && <Zap className="mr-1 inline h-3 w-3" />}
                    {MODE_LABELS[m]}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </header>

        {/* Sohbet Alanı */}
        <main className="flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto max-w-4xl space-y-6">
            {messages.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-16 text-center">
                <h2 className="font-display text-2xl font-semibold text-[#f3e8dc] sm:text-3xl">
                  Item&apos;larını ve Build&apos;ini Canlı PoE 2 Verileriyle Analiz Et
                </h2>
                <p className="mt-2.5 max-w-xl text-sm text-[#a89495]">
                  Sınıfını, pasif ağacını yaz veya oyundan{" "}
                  <kbd className="rounded border border-[#4a2023] bg-[#160b0c] px-1.5 py-0.5 font-mono text-xs text-[#e2b66d]">
                    Ctrl+C
                  </kbd>{" "}
                  ile item&apos;larını yapıştır — her şey bu oturumun{" "}
                  <span className="text-[#e2b66d]">Build Hafızası</span> içine otomatik kaydedilir.
                </p>

                <div className="mt-6 flex max-w-xl items-start gap-2.5 rounded-lg border border-[#4a2023] bg-[#140a0b]/90 px-4 py-3 text-left text-xs text-[#d6c2c3]">
                  <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#e05252]" />
                  <span>
                    <strong className="text-[#f2d6d6]">Mobalytics Uyarısı:</strong>{" "}
                    Üst bardaki <span className="font-semibold text-[#f2d6d6]">+ Mobalytics</span>{" "}
                    modunu <strong>sadece build karşılaştırması için</strong> aç. Item, skill,
                    pasif ağaç ve oyun mekanikleri için{" "}
                    <span className="font-semibold text-[#e2b66d]">Sadece Wiki</span> yeterlidir.
                  </span>
                </div>
              </div>
            ) : (
              messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${
                    msg.role === "user" ? "justify-end" : "justify-start"
                  }`}
                >
                  {msg.role === "user" ? (
                    <div className="max-w-[90%] rounded-lg border border-[#4a1f22] bg-[#160c0d] px-4 py-3 text-sm leading-relaxed text-[#efe5dc] sm:max-w-[80%]">
                      <div className="whitespace-pre-wrap">{msg.content}</div>
                    </div>
                  ) : (
                    <div className="w-full border-l-2 border-[#9e2b2b] pl-4 sm:pl-5">
                      <div className="mb-2 flex items-center text-xs">
                        <span className="font-display font-semibold tracking-wide text-[#e2b66d]">
                          PoE 2 Oracle
                        </span>
                      </div>

                      {msg.statuses && msg.statuses.length > 0 && (
                        <div className="mb-3 space-y-1">
                          {msg.statuses.map((st, idx) => {
                            const isLatest =
                              msg.isStreaming && idx === msg.statuses!.length - 1;
                            return (
                              <div
                                key={`${st}-${idx}`}
                                className="flex items-center gap-2 text-xs text-[#9e8688]"
                              >
                                {isLatest ? (
                                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#e05252]" />
                                ) : (
                                  <BookOpen className="h-3.5 w-3.5 text-[#c89b54]" />
                                )}
                                <span>{st}</span>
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
                          <span>Wraeclast kayıtları taranıyor...</span>
                        </div>
                      ) : null}

                      {msg.error && (
                        <div className="mt-3 rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-2 text-xs text-[#f2a7a7]">
                          {msg.error}
                        </div>
                      )}

                      {msg.sources && msg.sources.length > 0 && (
                        <div className="mt-4 border-t border-[#261315] pt-3">
                          <div className="mb-2 text-[11px] font-medium tracking-wider text-[#8e7476]">
                            Doğrulanan Kaynaklar
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {msg.sources.map((src) => (
                              <a
                                key={src.url}
                                href={src.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className={`inline-flex items-center gap-1.5 rounded border px-2 py-1 text-xs transition hover:brightness-125 ${domainBadgeClass(
                                  src.domain
                                )}`}
                              >
                                <span className="max-w-[220px] truncate">
                                  {src.title}
                                </span>
                                <ExternalLink className="h-3 w-3 shrink-0 opacity-75" />
                              </a>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
            <div ref={bottomRef} />
          </div>
        </main>

        {/* Alt Yüzen Mesaj Kutusu (Drag & Drop Destekli) */}
        <footer
          className="bg-transparent px-4 pb-4 pt-2"
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          <div className="mx-auto max-w-4xl">
            <div
              className={`rounded-lg border p-2 shadow-[0_8px_32px_rgba(0,0,0,0.75)] transition ${
                isDragOver
                  ? "border-2 border-dashed border-[#e2b66d] bg-[#1c0e10]"
                  : "border-[#4a2023] bg-[#0f090a]/95 focus-within:border-[#8f2929]"
              }`}
            >
              {isDragOver && (
                <div className="mb-2 rounded border border-[#e2b66d]/40 bg-[#23150b] px-3 py-1.5 text-center text-xs font-medium text-[#f3dca4]">
                  Buraya bırak — Neon bu builddeki rolünü analiz etsin!
                </div>
              )}

              {/* Sürüklenen / Seçilen Mobalytics Item & Skill Chip'leri */}
              {attachedElements.length > 0 && (
                <div className="mb-2 flex flex-wrap gap-1.5 px-1">
                  {attachedElements.map((el) => (
                    <div
                      key={`${el.kind}-${el.name}`}
                      className="inline-flex items-center gap-2 rounded border border-[#7a5828]/70 bg-[#1a110a] py-1 pl-1.5 pr-2 text-xs text-[#f3dca4]"
                    >
                      {el.icon_url && (
                        <img
                          src={el.icon_url}
                          alt={el.name}
                          className="h-6 w-6 rounded border border-[#3a1c1e] bg-[#080506] object-contain"
                        />
                      )}
                      <div className="leading-tight">
                        <div className="font-semibold">{el.name}</div>
                        <div className="text-[10px] text-[#b89f78]">{el.subtitle}</div>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          setAttachedElements((prev) =>
                            prev.filter((x) => !(x.kind === el.kind && x.name === el.name))
                          )
                        }
                        className="ml-0.5 rounded p-0.5 text-[#a88e68] hover:bg-[#2a150e] hover:text-white"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <div className="flex items-end gap-2">
                <button
                  type="button"
                  onClick={() => setItemModalOpen(true)}
                  className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded border border-[#4a2023] bg-[#1b0e10] px-3 text-xs font-medium text-[#e2b66d] transition hover:border-[#8f2929] hover:text-[#f3d49a]"
                  title="Oyundan Ctrl+C ile kopyaladığın PoE 2 item metnini yapıştır"
                >
                  <ClipboardPaste className="h-4 w-4" />
                  <span className="hidden sm:inline">Item Yapıştır</span>
                </button>

                <textarea
                  ref={textareaRef}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  rows={1}
                  placeholder={
                    attachedElements.length > 0
                      ? "Bu item/skill hakkında sor (ör. 'Bu neden burda, ne işe yarıyor?') veya direkt Gönder'e bas..."
                      : "Build, pasif ağaç sor, sağdan item sürükle veya Ctrl+C item yapıştır..."
                  }
                  className="min-h-[40px] flex-1 resize-none overflow-hidden bg-transparent px-2 py-2.5 text-sm leading-5 text-[#f0e5d8] placeholder:text-[#7f6365] focus:outline-none"
                />

                {isStreaming ? (
                  <button
                    type="button"
                    onClick={handleStop}
                    className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded border border-[#9e2b2b] bg-[#2c1113] px-3.5 text-xs font-semibold text-[#f5d4d4] transition hover:bg-[#3d171a]"
                  >
                    <Square className="h-3.5 w-3.5 fill-current" />
                    Durdur
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => sendMessage()}
                    disabled={!input.trim() && attachedElements.length === 0}
                    className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded border border-transparent bg-gradient-to-r from-[#8f2424] to-[#b53333] px-4 text-xs font-semibold text-white shadow-[0_0_16px_rgba(181,51,51,0.35)] transition hover:brightness-110 disabled:opacity-40 disabled:shadow-none"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Gönder
                  </button>
                )}
              </div>
            </div>
            <p className="mt-2 text-center text-[11px] text-[#7a6163]">
              Sağ panelden Mobalytics build linki yükleyip item/skill kartlarını sohbete sürükleyebilirsin.
            </p>
          </div>
        </footer>
      </div>

      {/* Sağ Mobalytics Görsel Build Paneli */}
      {inspectorOpen && (
        <MobalyticsPanel
          sessionId={activeSessionId}
          build={loadedBuild}
          activeVariantIdx={activeVariantIdx}
          onBuildLoaded={setLoadedBuild}
          onVariantChange={setActiveVariantIdx}
          onSelectElement={attachElement}
          onClose={() => setInspectorOpen(false)}
        />
      )}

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
