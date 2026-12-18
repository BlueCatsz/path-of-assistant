"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { ItemRating } from "@/lib/api";

const COLORS: Record<string, { backgroundColor: string; color: string }> = {
  Excellent: { backgroundColor: "#6fd584", color: "#04140a" },
  Good: { backgroundColor: "#b3c85c", color: "#111405" },
  OK: { backgroundColor: "#c8ad84", color: "#1d150a" },
  Weak: { backgroundColor: "#e08b4c", color: "#1f0f03" },
  "Very weak": { backgroundColor: "#e06666", color: "#1f0606" },
};

export function ratingColors(rating: string) {
  return COLORS[rating] ?? { backgroundColor: "#5a5a5a", color: "#f2f2f2" };
}

const WIDTH = 340;
const MARGIN = 8;

/** Why an equipped item got its rating: mod tiers and what PoB2 says the character loses without it. */
export default function ItemRatingPopover({ item, box }: { item: ItemRating; box: DOMRect }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [top, setTop] = useState(box.top);

  useLayoutEffect(() => {
    const height = ref.current?.offsetHeight ?? 0;
    setTop(Math.max(MARGIN, Math.min(box.top, window.innerHeight - height - MARGIN)));
  }, [item, box]);

  const fitsRight = box.right + 12 + WIDTH <= window.innerWidth - MARGIN;
  const left = fitsRight ? box.right + 12 : Math.max(MARGIN, box.left - WIDTH - 12);

  return (
    <div
      ref={ref}
      className="pointer-events-none fixed z-[60] space-y-2.5 rounded-lg border border-[#3a2a1a] bg-[#0e0a0b] p-3.5 text-[11px] leading-relaxed shadow-[0_18px_48px_rgba(0,0,0,0.82)]"
      style={{ left, top, width: WIDTH }}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="min-w-0 truncate text-[13px] font-semibold text-white">{item.name}</span>
        {item.rating && (
          <span className="shrink-0 rounded-full px-2 py-0.5 font-bold" style={ratingColors(item.rating)}>
            {item.rating}
          </span>
        )}
      </div>

      <div className="text-[#c3b092]">
        {item.reasons.map((reason) => (
          <div key={reason}>{reason}</div>
        ))}
      </div>

      {item.mods.length > 0 && (
        <div>
          {item.mods.map((mod, i) => (
            <div key={i} className="flex gap-2 text-[#e8dcc8]">
              <span
                className="w-16 shrink-0 font-bold"
                style={{ color: mod.type === "Prefix" ? "#e2b35c" : mod.type ? "#7fb6e6" : "#8a7a5a" }}
              >
                {mod.type ? `${mod.type} T${mod.tier}` : "No tier"}
              </span>
              <span>{mod.lines.join(" / ")}</span>
            </div>
          ))}
        </div>
      )}

      <div>
        <div className="font-bold text-[#e58a6a]">If removed (PoB2)</div>
        {item.impact === null ? (
          <div className="text-[#8a7a5a]">PoB2 could not calculate this</div>
        ) : item.impact.length === 0 ? (
          <div className="text-[#8a7a5a]">No change to the tracked stats</div>
        ) : (
          <div className="flex flex-wrap gap-x-3 text-[#a99577]">
            {item.impact.map((change) => (
              <span key={change.label}>
                {change.label}{" "}
                <span className={change.text.startsWith("-") ? "font-bold text-[#ef8f72]" : "font-bold text-[#86d996]"}>
                  {change.text}
                </span>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
