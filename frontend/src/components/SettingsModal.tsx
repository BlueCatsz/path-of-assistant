"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, ChevronDown, Loader2, Settings, X } from "lucide-react";
import OverlaySettingsPanel from "./OverlaySettingsPanel";
import {
  AppSettings,
  getAppSettings,
  setOpenInAppWindow,
  setPriceCheckEnabled,
} from "@/lib/settings";
import { ModelOption } from "@/lib/api";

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

interface ProviderGroup {
  name: string;
  models: ModelRow[];
}

function groupModels(models: ModelOption[]): ProviderGroup[] {
  const providers: ProviderGroup[] = [];
  for (const m of models) {
    const label = m.label.trim();
    const match = label.match(/^(.+?)(?:\s+\(([^)]+)\))?$/);
    const base = (match?.[1] ?? label).trim();
    const paren = (match?.[2] ?? "").trim();
    const words = base.split(/\s+/);

    let provider: string;
    let modelName: string;
    let effort: string;
    if (words.length >= 2) {
      provider = words[0];
      modelName = words.slice(1).join(" ");
      effort = paren;
    } else if (paren) {
      provider = base;
      modelName = paren;
      effort = "";
    } else {
      provider = "Other";
      modelName = base;
      effort = "";
    }

    let pGroup = providers.find((p) => p.name.toLowerCase() === provider.toLowerCase());
    if (!pGroup) {
      pGroup = { name: provider, models: [] };
      providers.push(pGroup);
    }
    let mRow = pGroup.models.find((r) => r.name.toLowerCase() === modelName.toLowerCase());
    if (!mRow) {
      mRow = { name: modelName, options: [] };
      pGroup.models.push(mRow);
    }
    mRow.options.push({ id: m.id, effort });
  }
  for (const p of providers) {
    for (const r of p.models) {
      r.options.sort(
        (a, b) =>
          (EFFORT_ORDER[a.effort.toLowerCase()] ?? 99) -
          (EFFORT_ORDER[b.effort.toLowerCase()] ?? 99)
      );
    }
  }
  return providers;
}

interface SettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  availableModels: ModelOption[];
  selectedModel: string;
  onSelectModel: (modelId: string) => void;
}

export default function SettingsModal({
  isOpen,
  onClose,
  availableModels,
  selectedModel,
  onSelectModel,
}: SettingsModalProps) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const modelMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!modelMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (modelMenuRef.current && !modelMenuRef.current.contains(e.target as Node)) {
        setModelMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setModelMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [modelMenuOpen]);

  useEffect(() => {
    if (!isOpen) setModelMenuOpen(false);
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    setError(null);
    getAppSettings()
      .then((s) => {
        if (!cancelled) setSettings(s);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load settings.");
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const price = settings?.trade_price_check;
  const selectedModelLabel =
    availableModels.find((m) => m.id === selectedModel)?.label || "Auto (default)";
  const providerGroups = groupModels(availableModels);
  const showGroupHeaders = providerGroups.length > 1;

  const handleToggle = async () => {
    if (!price || price.locked || saving) return;
    setSaving(true);
    setError(null);
    try {
      setSettings(await setPriceCheckEnabled(!price.enabled));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the setting.");
    } finally {
      setSaving(false);
    }
  };

  const handleToggleAppWindow = async () => {
    if (!settings || saving) return;
    setSaving(true);
    setError(null);
    try {
      setSettings(await setOpenInAppWindow(!settings.open_in_app_window));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the setting.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-lg border border-[#4f2428] bg-[#0d0809] shadow-[0_24px_64px_rgba(0,0,0,0.88)]">
        <div className="flex items-center justify-between border-b border-[#2a1618] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <Settings className="h-5 w-5 text-[#dfba78]" />
            <h2 className="font-display text-base font-semibold text-[#f3e9dc]">Settings</h2>
          </div>
          <button
            onClick={onClose}
            className="rounded p-1.5 text-[#9c8985] transition hover:bg-[#1d1012] hover:text-[#f3e9dc]"
            aria-label="Close"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4 p-5">
          {availableModels.length > 0 && (
            <div className="rounded border border-[#3a1e20] bg-[#090607] p-4">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <div className="text-sm font-semibold text-[#f3e9dc]">AI model</div>
                  <p className="mt-0.5 text-xs text-[#9c8985]">
                    Model used for chat replies. Saved in this browser.
                  </p>
                </div>
                <div ref={modelMenuRef} className="relative shrink-0">
                  <button
                    type="button"
                    aria-label="Select AI model"
                    aria-haspopup="listbox"
                    aria-expanded={modelMenuOpen}
                    onClick={() => setModelMenuOpen((open) => !open)}
                    className={`inline-flex min-w-[196px] max-w-[230px] items-center justify-between gap-2 rounded border bg-[#160b0d] px-2.5 py-1.5 text-xs transition ${
                      modelMenuOpen
                        ? "border-[#dfba78] text-[#f3dca4]"
                        : "border-[#4a2023] text-[#f3e9dc] hover:border-[#8f2929]"
                    }`}
                  >
                    <span className="truncate">{selectedModelLabel}</span>
                    <ChevronDown
                      className={`h-3.5 w-3.5 shrink-0 text-[#9c8985] transition-transform ${
                        modelMenuOpen ? "rotate-180 text-[#dfba78]" : ""
                      }`}
                    />
                  </button>
                  {modelMenuOpen && (
                    <div
                      role="listbox"
                      aria-label="AI models"
                      className="absolute right-0 z-20 mt-1.5 max-h-80 w-[320px] overflow-y-auto rounded border border-[#4f2428] bg-[#0d0809] py-1 shadow-[0_16px_40px_rgba(0,0,0,0.92)]"
                    >
                      <button
                        type="button"
                        role="option"
                        aria-selected={selectedModel === ""}
                        onClick={() => {
                          onSelectModel("");
                          setModelMenuOpen(false);
                        }}
                        className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
                          selectedModel === ""
                            ? "bg-[#1c1508] text-[#dfba78]"
                            : "text-[#e6dfd7] hover:bg-[#1d1012] hover:text-[#f3e9dc]"
                        }`}
                      >
                        <span className="truncate">Auto (default)</span>
                        {selectedModel === "" && (
                          <Check className="h-3.5 w-3.5 shrink-0 text-[#dfba78]" />
                        )}
                      </button>

                      {providerGroups.map((group) => (
                        <div key={group.name} className="mt-1 border-t border-[#2a1618] pt-1">
                          {showGroupHeaders && (
                            <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#8a7672]">
                              {group.name}
                            </div>
                          )}
                          {group.models.map((row) => {
                            const hasEfforts = row.options.some((o) => o.effort !== "");
                            if (!hasEfforts && row.options.length === 1) {
                              const opt = row.options[0];
                              const active = opt.id === selectedModel;
                              return (
                                <button
                                  key={opt.id}
                                  type="button"
                                  role="option"
                                  aria-selected={active}
                                  onClick={() => {
                                    onSelectModel(opt.id);
                                    setModelMenuOpen(false);
                                  }}
                                  className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
                                    active
                                      ? "bg-[#1c1508] text-[#dfba78]"
                                      : "text-[#e6dfd7] hover:bg-[#1d1012] hover:text-[#f3e9dc]"
                                  }`}
                                >
                                  <span className="truncate">{row.name}</span>
                                  {active && (
                                    <Check className="h-3.5 w-3.5 shrink-0 text-[#dfba78]" />
                                  )}
                                </button>
                              );
                            }
                            const rowActive = row.options.some((o) => o.id === selectedModel);
                            return (
                              <div
                                key={`${group.name}:${row.name}`}
                                className={`flex items-center justify-between gap-2 px-3 py-1.5 text-xs ${
                                  rowActive ? "bg-[#150f08]" : ""
                                }`}
                              >
                                <span
                                  className={`truncate ${
                                    rowActive ? "text-[#f3dca4]" : "text-[#e6dfd7]"
                                  }`}
                                >
                                  {row.name}
                                </span>
                                <div className="flex shrink-0 items-center gap-1">
                                  {row.options.map((opt) => {
                                    const active = opt.id === selectedModel;
                                    return (
                                      <button
                                        key={opt.id}
                                        type="button"
                                        role="option"
                                        aria-selected={active}
                                        onClick={() => {
                                          onSelectModel(opt.id);
                                          setModelMenuOpen(false);
                                        }}
                                        className={`rounded border px-1.5 py-0.5 text-[10px] font-medium transition ${
                                          active
                                            ? "border-[#dfba78] bg-[#6e4a1f] text-[#f3e9dc]"
                                            : "border-[#3a1e20] bg-[#160b0d] text-[#c9b7b0] hover:border-[#8f2929] hover:text-[#f3e9dc]"
                                        }`}
                                      >
                                        {opt.effort || "Default"}
                                      </button>
                                    );
                                  })}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {!settings && !error && (
            <div className="flex items-center gap-2 text-xs text-[#9c8985]">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading settings…
            </div>
          )}

          {price && (
            <div className="rounded border border-[#3a1e20] bg-[#090607] p-4">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <div className="text-sm font-semibold text-[#f3e9dc]">Live price check</div>
                  <p className="mt-0.5 text-xs text-[#9c8985]">
                    Lets the assistant look up current asking prices on the PoE 2 trade site. Off by
                    default. Trade search links work either way.
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={price.enabled}
                  aria-label="Live price check"
                  onClick={handleToggle}
                  disabled={price.locked || saving}
                  className={`relative mt-0.5 h-6 w-11 shrink-0 rounded-full border transition disabled:cursor-not-allowed disabled:opacity-50 ${
                    price.enabled
                      ? "border-[#dfba78] bg-[#6e4a1f]"
                      : "border-[#4a2225] bg-[#190e10]"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 rounded-full bg-[#f3dca4] transition-all ${
                      price.enabled ? "left-[22px]" : "left-0.5"
                    }`}
                    style={{ height: 18, width: 18 }}
                  />
                </button>
              </div>

              <div className="mt-3 flex gap-2 rounded border border-[#7a5a1e]/60 bg-[#1c1508] px-3 py-2.5 text-xs leading-relaxed text-[#e9cf94]">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#dfba78]" />
                <div>
                  <span className="font-semibold">Risk: </span>
                  {price.risk_note}
                </div>
              </div>

              <p className="mt-2.5 text-[11px] text-[#8a7672]">
                {price.locked
                  ? "Fixed by the TRADE_PRICE_CHECK_ENABLED environment variable this app was started with. Remove it to use this switch."
                  : `Currently ${price.enabled ? "on" : "off"}. Your choice is saved and stays until you change it.`}
              </p>
            </div>
          )}

          {settings && (
            <div className="rounded border border-[#3a1e20] bg-[#090607] p-4">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <div className="text-sm font-semibold text-[#f3e9dc]">
                    Open in standalone window
                  </div>
                  <p className="mt-0.5 text-xs text-[#9c8985]">
                    When on, the shortcut opens Chrome or Edge without tabs or an address bar. Turn
                    off to open in your default browser. Applies next time you launch the app.
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={settings.open_in_app_window}
                  aria-label="Open in standalone window"
                  onClick={handleToggleAppWindow}
                  disabled={saving}
                  className={`relative mt-0.5 h-6 w-11 shrink-0 rounded-full border transition disabled:cursor-not-allowed disabled:opacity-50 ${
                    settings.open_in_app_window
                      ? "border-[#dfba78] bg-[#6e4a1f]"
                      : "border-[#4a2225] bg-[#190e10]"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 rounded-full bg-[#f3dca4] transition-all ${
                      settings.open_in_app_window ? "left-[22px]" : "left-0.5"
                    }`}
                    style={{ height: 18, width: 18 }}
                  />
                </button>
              </div>
            </div>
          )}

          <OverlaySettingsPanel />

          {error && (
            <div className="rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-2 text-xs text-[#f2a7a7]">
              {error}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
