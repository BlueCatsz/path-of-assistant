"use client";

import { useEffect, useState } from "react";

const DONE_KEY = "poa_onboarding_done";

/** Whether to open the window by itself: only until it was closed once. */
function setupNeverSeen(): boolean {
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

/** The Setup window, and the way from it to the settings and back. */
export function useSetupWindow(setSettingsOpen: (open: boolean) => void) {
  const [open, setOpen] = useState(false);
  const [openedSettings, setOpenedSettings] = useState(false);
  useEffect(() => setOpen(setupNeverSeen()), []);

  return {
    open,
    openedSettings,
    show: () => setOpen(true),
    close: () => {
      rememberSetupSeen();
      setOpen(false);
    },
    goToSettings: () => {
      setOpen(false);
      setOpenedSettings(true);
      setSettingsOpen(true);
    },
    /** Closing the settings goes back to the Setup window that opened them. */
    settingsClosed: () => {
      if (openedSettings) setOpen(true);
      setOpenedSettings(false);
    },
  };
}
