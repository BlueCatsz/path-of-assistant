export type ModelMode = "auto" | "fast" | "deep";
export type SourcesMode = "wiki_only" | "full";

export interface SourceCitation {
  title: string;
  url: string;
  domain: string;
}

export interface UsageStats {
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
}

export interface ChatMessagePayload {
  role: "user" | "assistant";
  content: string;
}

export interface ParsedPoEItem {
  item_class?: string;
  rarity?: string;
  name?: string;
  base_type?: string;
  item_level?: number;
  quality?: number;
  dps?: {
    physical_dps: number;
    elemental_dps: number;
    chaos_dps: number;
    total_dps: number;
    attacks_per_second: number;
    critical_hit_chance_pct?: number;
  };
  defences?: Record<string, number>;
  resistances?: Record<string, number>;
  highlights?: Record<string, number>;
  mods?: string[];
}

export type StreamEvent =
  | { type: "meta"; model: string; route_reason: string }
  | { type: "status"; tool: string; label: string }
  | { type: "token"; text: string }
  | { type: "citations"; sources: SourceCitation[] }
  | { type: "done"; usage: UsageStats }
  | { type: "error"; message: string };

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export async function parsePoE2Items(rawText: string): Promise<ParsedPoEItem[]> {
  const res = await fetch(`${API_BASE}/api/parse-item`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ raw_text: rawText }),
  });
  if (!res.ok) {
    throw new Error(`Failed to parse item (${res.status})`);
  }
  const data = await res.json();
  return data.items || [];
}

export async function streamChat(
  messages: ChatMessagePayload[],
  mode: ModelMode,
  sourcesMode: SourcesMode,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ messages, mode, sources_mode: sourcesMode }),
    signal,
  });

  if (!res.ok || !res.body) {
    const errText = await res.text().catch(() => "Unknown server error");
    onEvent({ type: "error", message: `API error (${res.status}): ${errText}` });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";

    for (const part of parts) {
      const line = part
        .split("\n")
        .find((l) => l.startsWith("data: "));
      if (!line) continue;
      const jsonStr = line.slice(6).trim();
      if (!jsonStr) continue;
      try {
        const parsed = JSON.parse(jsonStr) as StreamEvent;
        onEvent(parsed);
      } catch {
        // Ignore partial or malformed SSE lines
      }
    }
  }
}
