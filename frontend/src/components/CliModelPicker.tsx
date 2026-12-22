"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Loader2 } from "lucide-react";
import { ModelOption, fetchAvailableModels } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const EFFORT_ORDER: Record<string, number> = {
  low: 0,
  medium: 1,
  high: 2,
  xhigh: 3,
};

interface ModelRow {
  name: string;
  options: { id: string; effort: string }[];
}

interface ModelGroup {
  name: string;
  models: ModelRow[];
}

/** agy labels read "Gemini Neon (High)": one row per model, with a button for each effort. */
function splitAgyLabel(label: string): { group: string; name: string; effort: string } {
  const match = label.match(/^(.+?)(?:\s+\(([^)]+)\))?$/);
  const base = (match?.[1] ?? label).trim();
  const paren = (match?.[2] ?? "").trim();
  const words = base.split(/\s+/);
  if (words.length >= 2) return { group: words[0], name: words.slice(1).join(" "), effort: paren };
  if (paren) return { group: base, name: paren, effort: "" };
  return { group: "Other", name: base, effort: "" };
}

function groupModels(cli: string, models: ModelOption[]): ModelGroup[] {
  const groups: ModelGroup[] = [];
  for (const m of models) {
    const label = m.label.trim();
    const slash = cli === "opencode" ? label.indexOf("/") : -1;
    const { group, name, effort } =
      cli === "agy"
        ? splitAgyLabel(label)
        : { group: label.slice(0, Math.max(slash, 0)), name: label.slice(slash + 1), effort: "" };

    let g = groups.find((x) => x.name.toLowerCase() === group.toLowerCase());
    if (!g) groups.push((g = { name: group, models: [] }));
    let row = g.models.find((x) => x.name.toLowerCase() === name.toLowerCase());
    if (!row) g.models.push((row = { name, options: [] }));
    row.options.push({ id: m.id, effort });
  }
  for (const g of groups)
    for (const row of g.models)
      row.options.sort(
        (a, b) =>
          (EFFORT_ORDER[a.effort.toLowerCase()] ?? 99) - (EFFORT_ORDER[b.effort.toLowerCase()] ?? 99),
      );
  return groups;
}

interface CliModelPickerProps {
  cli: string;
  cliLabel: string;
  /** "" = chosen automatically */
  selected: string;
  disabled: boolean;
  onSelect: (model: string) => void;
}

export default function CliModelPicker({
  cli,
  cliLabel,
  selected,
  disabled,
  onSelect,
}: CliModelPickerProps) {
  const { t } = useI18n();
  const [models, setModels] = useState<ModelOption[] | null>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    setModels(null);
    fetchAvailableModels(cli)
      .then((res) => {
        if (!cancelled) setModels(res.models);
      })
      .catch(() => {
        if (!cancelled) setModels([]);
      });
    return () => {
      cancelled = true;
    };
  }, [cli]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const choose = (id: string) => {
    setOpen(false);
    setQuery("");
    if (id !== selected) onSelect(id);
  };

  const typed = query.trim();
  const needle = typed.toLowerCase();
  const matches = (models ?? []).filter(
    (m) => m.id.toLowerCase().includes(needle) || m.label.toLowerCase().includes(needle),
  );
  const exact = models?.find((m) => m.id.toLowerCase() === needle);
  const groups = groupModels(cli, matches);
  const selectedLabel = models?.find((m) => m.id === selected)?.label || selected || t("model.auto");

  const rowClass = (active: boolean) =>
    `flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
      active ? "bg-[#1c1508] text-[#dfba78]" : "text-[#e6dfd7] hover:bg-[#1d1012] hover:text-[#f3e9dc]"
    }`;
  const row = (id: string, label: string) => (
    <button
      key={id}
      type="button"
      role="option"
      aria-selected={id === selected}
      onClick={() => choose(id)}
      className={rowClass(id === selected)}
    >
      <span className="truncate" title={label}>
        {label}
      </span>
      {id === selected && <Check className="h-3.5 w-3.5 shrink-0 text-[#dfba78]" />}
    </button>
  );

  return (
    <div className="flex items-center justify-between gap-4">
      <div>
        <div className="text-sm font-semibold text-[#f3e9dc]">{t("model.title", { cli: cliLabel })}</div>
        <p className="mt-0.5 text-xs text-[#9c8985]">
          {t("model.desc", { cli: cliLabel })}
        </p>
      </div>
      <div ref={rootRef} className="relative shrink-0">
        <button
          type="button"
          aria-label={t("model.title", { cli: cliLabel })}
          aria-haspopup="listbox"
          aria-expanded={open}
          disabled={disabled}
          onClick={() => setOpen((o) => !o)}
          className={`inline-flex w-[196px] items-center justify-between gap-2 rounded border bg-[#160b0d] px-2.5 py-1.5 text-xs transition disabled:opacity-50 ${
            open
              ? "border-[#dfba78] text-[#f3dca4]"
              : "border-[#4a2023] text-[#f3e9dc] hover:border-[#8f2929]"
          }`}
        >
          <span className="truncate" title={selectedLabel}>
            {selectedLabel}
          </span>
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-[#9c8985] transition-transform ${
              open ? "rotate-180 text-[#dfba78]" : ""
            }`}
          />
        </button>
        {open && (
          <div className="absolute right-0 z-20 mt-1.5 w-[320px] rounded border border-[#4f2428] bg-[#0d0809] shadow-[0_16px_40px_rgba(0,0,0,0.92)]">
            <div className="border-b border-[#2a1618] p-2">
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && typed) choose(exact?.id ?? typed);
                }}
                placeholder={t(models?.length ? "model.search" : "model.type")}
                aria-label={t("model.title", { cli: cliLabel })}
                spellCheck={false}
                maxLength={120}
                className="w-full rounded border border-[#4a2023] bg-[#160b0d] px-2 py-1.5 text-xs text-[#f3e9dc] placeholder:text-[#8a7672] focus:border-[#dfba78] focus:outline-none"
              />
            </div>
            <div role="listbox" aria-label={t("model.title", { cli: cliLabel })} className="max-h-72 overflow-y-auto py-1">
              {!typed && row("", t("model.auto"))}
              {models === null && (
                <div className="flex items-center gap-2 px-3 py-1.5 text-xs text-[#9c8985]">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  {t("model.loading")}
                </div>
              )}
              {models?.length === 0 && !typed && (
                <p className="px-3 py-1.5 text-[11px] leading-relaxed text-[#8a7672]">
                  {t("model.no_list", { cli: cliLabel })}
                </p>
              )}
              {typed && !exact && row(typed, t("model.use", { name: typed }))}
              {groups.map((group) => (
                <div key={group.name} className="mt-1 border-t border-[#2a1618] pt-1">
                  {group.name && groups.length > 1 && (
                    <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#8a7672]">
                      {group.name}
                    </div>
                  )}
                  {group.models.map((m) => {
                    if (m.options.length === 1 && !m.options[0].effort) return row(m.options[0].id, m.name);
                    const rowActive = m.options.some((o) => o.id === selected);
                    return (
                      <div
                        key={m.name}
                        className={`flex items-center justify-between gap-2 px-3 py-1.5 text-xs ${
                          rowActive ? "bg-[#150f08] text-[#f3dca4]" : "text-[#e6dfd7]"
                        }`}
                      >
                        <span className="truncate">{m.name}</span>
                        <div className="flex shrink-0 items-center gap-1">
                          {m.options.map((o) => (
                            <button
                              key={o.id}
                              type="button"
                              role="option"
                              aria-selected={o.id === selected}
                              aria-label={`${m.name} ${o.effort || t("model.default")}`}
                              onClick={() => choose(o.id)}
                              className={`rounded border px-1.5 py-0.5 text-[10px] font-medium transition ${
                                o.id === selected
                                  ? "border-[#dfba78] bg-[#6e4a1f] text-[#f3e9dc]"
                                  : "border-[#3a1e20] bg-[#160b0d] text-[#c9b7b0] hover:border-[#8f2929] hover:text-[#f3e9dc]"
                              }`}
                            >
                              {o.effort || t("model.default")}
                            </button>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
