"use client";

import { useEffect, useRef, useState } from "react";
import {
  BookOpen,
  ClipboardPaste,
  ExternalLink,
  Info,
  Loader2,
  RotateCcw,
  Send,
  Square,
  Zap,
} from "lucide-react";
import {
  ModelMode,
  SourceCitation,
  SourcesMode,
  UsageStats,
  streamChat,
} from "@/lib/api";
import ItemPasteModal from "./ItemPasteModal";
import MarkdownRenderer from "./MarkdownRenderer";

interface UIMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  statuses?: string[];
  sources?: SourceCitation[];
  modelLabel?: string;
  usage?: UsageStats;
  isStreaming?: boolean;
  error?: string;
}

function domainBadgeClass(domain: string): string {
  if (domain.includes("mobalytics")) {
    return "border-[#6b2f5c]/50 bg-[#23101f] text-[#e0a8d4]";
  }
  if (domain.includes("poe2db")) {
    return "border-[#385470]/50 bg-[#101821] text-[#9cc4e4]";
  }
  return "border-[#5c4324]/60 bg-[#19120b] text-[#e2b66d]";
}

export default function ChatInterface() {
  const [messages, setMessages] = useState<UIMessage[]>([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ModelMode>("auto");
  const [sourcesMode, setSourcesMode] = useState<SourcesMode>("wiki_only");
  const [isStreaming, setIsStreaming] = useState(false);
  const [itemModalOpen, setItemModalOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.max(40, el.scrollHeight)}px`;
  }, [input]);

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    setMessages((prev) =>
      prev.map((m) => (m.isStreaming ? { ...m, isStreaming: false } : m))
    );
  };

  const handleReset = () => {
    if (isStreaming) handleStop();
    setMessages([]);
    setInput("");
  };

  const sendMessage = async (textOverride?: string) => {
    const content = (textOverride ?? input).trim();
    if (!content || isStreaming) return;

    const userMsg: UIMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content,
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
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat(
        nextHistory.map((m) => ({ role: m.role, content: m.content })),
        mode,
        sourcesMode,
        (event) => {
          setMessages((prev) =>
            prev.map((msg) => {
              if (msg.id !== assistantId) return msg;

              if (event.type === "meta") {
                return { ...msg, modelLabel: event.route_reason };
              }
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
                return { ...msg, isStreaming: false, usage: event.usage };
              }
              if (event.type === "error") {
                return { ...msg, isStreaming: false, error: event.message };
              }
              return msg;
            })
          );
        },
        controller.signal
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
                      : "Connection to backend failed.",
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
        : `Here is my item from Path of Exile 2. Analyze its stats and tell me how to optimize my build:\n\n${rawItemText}`
    );
  };

  return (
    <div className="vaal-bg flex h-screen flex-col">
      {/* Top Header */}
      <header className="sticky top-0 z-20 border-b border-[#2c1517] bg-[#090607]/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-sm border border-[#8f2929] bg-[#1b0b0c] font-display text-sm font-bold text-[#e05252] shadow-[0_0_16px_rgba(179,45,45,0.35)]">
              II
            </div>
            <div>
              <h1 className="font-display text-base font-semibold tracking-wide text-[#f0e5d8] sm:text-lg">
                PoE 2 Build &amp; Mechanics Oracle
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
            {/* Source Mode Toggle: Wiki Only vs + Mobalytics */}
            <div className="flex items-center rounded border border-[#3a1c1e] bg-[#0e0809] p-0.5 text-xs">
              <button
                onClick={() => setSourcesMode("wiki_only")}
                className={`rounded px-2.5 py-1 transition ${
                  sourcesMode === "wiki_only"
                    ? "bg-[#261113] font-medium text-[#e8b878]"
                    : "text-[#8c6e70] hover:text-[#dfd8cf]"
                }`}
                title="Use 100% free poe2wiki.net + Passive Skill Tree"
              >
                Wiki Only
              </button>
              <button
                onClick={() => setSourcesMode("full")}
                className={`rounded px-2.5 py-1 transition ${
                  sourcesMode === "full"
                    ? "bg-[#5c1919]/65 font-medium text-[#f5d8d8]"
                    : "text-[#8c6e70] hover:text-[#dfd8cf]"
                }`}
                title="Enable live Mobalytics build guide comparison"
              >
                + Mobalytics
              </button>
            </div>

            {/* Model Routing Mode */}
            <div className="flex items-center rounded border border-[#3a1c1e] bg-[#0e0809] p-0.5 text-xs">
              {(["auto", "fast", "deep"] as ModelMode[]).map((m) => (
                <button
                  key={m}
                  onClick={() => setMode(m)}
                  className={`rounded px-2.5 py-1 capitalize transition ${
                    mode === m
                      ? "bg-[#5c1919]/60 font-medium text-[#f3d4d4]"
                      : "text-[#8c6e70] hover:text-[#dfd8cf]"
                  }`}
                >
                  {m === "fast" && <Zap className="mr-1 inline h-3 w-3" />}
                  {m}
                </button>
              ))}
            </div>

            <button
              onClick={handleReset}
              className="inline-flex items-center gap-1.5 rounded border border-[#3a1c1e] bg-[#130a0b] px-3 py-1.5 text-xs text-[#cfc3bc] transition hover:border-[#7a282c] hover:text-[#f0e5d8]"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              New Chat
            </button>
          </div>
        </div>
      </header>

      {/* Main Chat Scroll Area */}
      <main className="flex-1 overflow-y-auto px-4 py-6">
        <div className="mx-auto max-w-4xl space-y-6">
          {messages.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <h2 className="font-display text-2xl font-semibold text-[#f3e8dc] sm:text-3xl">
                Compare Your Gear &amp; Build Against Live PoE 2 Data
              </h2>
              <p className="mt-2.5 max-w-xl text-sm text-[#a89495]">
                Ask about skills, passive tree paths, ascendancies, or paste your in-game items with{" "}
                <kbd className="rounded border border-[#4a2023] bg-[#160b0c] px-1.5 py-0.5 font-mono text-xs text-[#e2b66d]">
                  Ctrl+C
                </kbd>{" "}
                for exact DPS calculation and build advice.
              </p>

              <div className="mt-6 flex max-w-xl items-start gap-2.5 rounded-lg border border-[#4a2023] bg-[#140a0b]/90 px-4 py-3 text-left text-xs text-[#d6c2c3]">
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#e05252]" />
                <span>
                  <strong className="text-[#f2d6d6]">Mobalytics Notice:</strong>{" "}
                  Switch to <span className="font-semibold text-[#f2d6d6]">+ Mobalytics</span>{" "}
                  in the top bar <strong>only for build comparisons</strong>. Keep{" "}
                  <span className="font-semibold text-[#e2b66d]">Wiki Only</span>{" "}
                  selected for items, skills, passives, and game mechanics.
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

                    {/* Live Tool Activity Timeline */}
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

                    {/* Message Content */}
                    {msg.content ? (
                      <MarkdownRenderer content={msg.content} />
                    ) : msg.isStreaming ? (
                      <div className="flex items-center gap-2 text-xs text-[#9e8688]">
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-[#e05252]" />
                        <span>Consulting Wraeclast records...</span>
                      </div>
                    ) : null}

                    {/* Error Banner */}
                    {msg.error && (
                      <div className="mt-3 rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-2 text-xs text-[#f2a7a7]">
                        {msg.error}
                      </div>
                    )}

                    {/* Verified Citations */}
                    {msg.sources && msg.sources.length > 0 && (
                      <div className="mt-4 border-t border-[#261315] pt-3">
                        <div className="mb-2 text-[11px] font-medium tracking-wider text-[#8e7476]">
                          Verified Sources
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

      {/* Bottom Floating Composer (No Gray Bar) */}
      <footer className="bg-transparent px-4 pb-4 pt-2">
        <div className="mx-auto max-w-4xl">
          <div className="flex items-end gap-2 rounded-lg border border-[#4a2023] bg-[#0f090a]/95 p-2 shadow-[0_8px_32px_rgba(0,0,0,0.75)] focus-within:border-[#8f2929]">
            <button
              type="button"
              onClick={() => setItemModalOpen(true)}
              className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded border border-[#4a2023] bg-[#1b0e10] px-3 text-xs font-medium text-[#e2b66d] transition hover:border-[#8f2929] hover:text-[#f3d49a]"
              title="Paste Path of Exile 2 item text copied via Ctrl+C"
            >
              <ClipboardPaste className="h-4 w-4" />
              <span className="hidden sm:inline">Paste Item</span>
            </button>

            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={1}
              placeholder="Ask about a PoE 2 build, passive tree path, or paste your Ctrl+C item stats..."
              className="min-h-[40px] flex-1 resize-none overflow-hidden bg-transparent px-2 py-2.5 text-sm leading-5 text-[#f0e5d8] placeholder:text-[#7f6365] focus:outline-none"
            />

            {isStreaming ? (
              <button
                type="button"
                onClick={handleStop}
                className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded border border-[#9e2b2b] bg-[#2c1113] px-3.5 text-xs font-semibold text-[#f5d4d4] transition hover:bg-[#3d171a]"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                Stop
              </button>
            ) : (
              <button
                type="button"
                onClick={() => sendMessage()}
                disabled={!input.trim()}
                className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded border border-transparent bg-gradient-to-r from-[#8f2424] to-[#b53333] px-4 text-xs font-semibold text-white shadow-[0_0_16px_rgba(181,51,51,0.35)] transition hover:brightness-110 disabled:opacity-40 disabled:shadow-none"
              >
                <Send className="h-3.5 w-3.5" />
                Send
              </button>
            )}
          </div>
          <p className="mt-2 text-center text-[11px] text-[#7a6163]">
            Use <span className="text-[#e0a8d4]">+ Mobalytics</span> only for build comparisons;{" "}
            <span className="text-[#e2b66d]">Wiki Only</span> covers all PoE 2 items, passives, skills, and mechanics.
          </p>
        </div>
      </footer>

      <ItemPasteModal
        isOpen={itemModalOpen}
        onClose={() => setItemModalOpen(false)}
        onInsert={handleInsertItem}
      />
    </div>
  );
}
