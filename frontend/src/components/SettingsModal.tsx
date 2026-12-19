"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Loader2, Settings, X } from "lucide-react";
import OverlaySettingsPanel from "./OverlaySettingsPanel";
import {
  AppSettings,
  getAppSettings,
  setOpenInAppWindow,
  setPriceCheckEnabled,
} from "@/lib/settings";

interface SettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export default function SettingsModal({ isOpen, onClose }: SettingsModalProps) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
