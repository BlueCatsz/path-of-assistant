"use client";

import { useCallback, useEffect, useState } from "react";
import { Layers, Loader2 } from "lucide-react";
import { type OverlayWindowState, closeInGameOverlay, getOverlayWindow, launchInGameOverlay } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";

const LOOK = {
  topBar: {
    button: "shrink-0 gap-1.5 whitespace-nowrap px-2.5 py-1.5 hover:bg-[#291416]",
    label: "[@container(min-width:900px)]:inline",
  },
  chatBar: { button: "gap-1 px-2.5 py-1", label: "sm:inline" },
} as const;

/** Opens the in-game overlay. While it runs the button is lit, and closes it. */
export default function OverlayButton({
  place,
  onError,
}: {
  place: keyof typeof LOOK;
  onError: (message: string | null) => void;
}) {
  const { t } = useI18n();
  const [overlay, setOverlay] = useState<OverlayWindowState | null>(null);
  const [busy, setBusy] = useState(false);
  const running = Boolean(overlay?.overlay_running);
  const key = overlay?.drawer_key ?? '"';

  const refresh = useCallback(() => getOverlayWindow().then(setOverlay).catch(() => {}), []);
  useEffect(() => {
    void refresh();
    // It can also be opened or closed from the settings, or closed from its own window
    const timer = window.setInterval(refresh, 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const toggle = async () => {
    setBusy(true);
    onError(null);
    try {
      await (running ? closeInGameOverlay() : launchInGameOverlay());
      setOverlay((old) => old && { ...old, overlay_running: !running });
    } catch (err) {
      onError(errorText(running ? "err.overlay_response" : "err.overlay_launch", err));
    } finally {
      setBusy(false);
    }
  };

  const label = t(running ? "overlay.quit" : "nav.overlay");
  return (
    <button
      onClick={toggle}
      disabled={busy}
      className={`inline-flex items-center rounded border text-xs font-medium text-[#f6d99a] transition hover:border-[#dfba78] disabled:opacity-50 ${
        running ? "border-[#dfba78] bg-[#3a1c14]" : "border-[#6e3a2b] bg-[#1f1011]"
      } ${LOOK[place].button}`}
      title={t(running ? "nav.overlay_quit_tip" : "nav.overlay_tip", { key })}
      aria-label={label}
    >
      {busy ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin text-[#dfba78]" />
      ) : (
        <Layers className="h-3.5 w-3.5 text-[#dfba78]" />
      )}
      <span className={`hidden ${LOOK[place].label}`}>{label}</span>
    </button>
  );
}
