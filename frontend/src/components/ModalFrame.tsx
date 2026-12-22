"use client";

import { type ReactNode, useEffect } from "react";
import { X } from "lucide-react";
import { useI18n } from "@/lib/i18n";

interface ModalFrameProps {
  title: string;
  icon: ReactNode;
  /** One or more <p> under the title */
  note?: ReactNode;
  /** Buttons beside the close button */
  actions?: ReactNode;
  /** Tailwind class for the widest it gets */
  width?: string;
  onClose: () => void;
  children: ReactNode;
}

/** A window over the page: title bar, close button, and Escape to close. */
export default function ModalFrame({ title, icon, note, actions, width = "max-w-2xl", onClose, children }: ModalFrameProps) {
  const { t } = useI18n();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`flex max-h-[90vh] w-full ${width} flex-col overflow-hidden rounded-lg border border-[#4f2428] bg-[#0d0809] shadow-[0_24px_64px_rgba(0,0,0,0.88)]`}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[#2a1618] px-5 py-4">
          <div className="flex items-start gap-2.5">
            <span className="mt-0.5 shrink-0 text-[#dfba78] [&>svg]:h-5 [&>svg]:w-5">{icon}</span>
            <div className="text-xs text-[#9c8985]">
              <h2 className="font-display text-base font-semibold text-[#f3e9dc]">{title}</h2>
              {note}
            </div>
          </div>
          <div className="flex items-center gap-1">
            {actions}
            <button
              type="button"
              onClick={onClose}
              className="rounded p-1.5 text-[#9c8985] transition hover:bg-[#1d1012] hover:text-[#f3e9dc]"
              aria-label={t("settings.close")}
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>
        {children}
      </div>
    </div>
  );
}
