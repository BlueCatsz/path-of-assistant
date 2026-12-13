"use client";

import { useState } from "react";
import { Calculator, Check, ClipboardPaste, X } from "lucide-react";
import { ParsedPoEItem, parsePoE2Items } from "@/lib/api";

interface ItemPasteModalProps {
  isOpen: boolean;
  onClose: () => void;
  onInsert: (rawItemText: string) => void;
}

export default function ItemPasteModal({
  isOpen,
  onClose,
  onInsert,
}: ItemPasteModalProps) {
  const [rawText, setRawText] = useState("");
  const [parsed, setParsed] = useState<ParsedPoEItem[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const handlePreview = async () => {
    if (!rawText.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const items = await parsePoE2Items(rawText);
      if (items.length === 0) {
        setError(
          "No valid PoE 2 Ctrl+C item block detected. Hover an item in-game and press Ctrl+C."
        );
      }
      setParsed(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to parse item.");
    } finally {
      setLoading(false);
    }
  };

  const handleInsert = () => {
    if (!rawText.trim()) return;
    onInsert(rawText.trim());
    setRawText("");
    setParsed(null);
    setError(null);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="w-full max-w-2xl rounded-lg border border-[#5a2428] bg-[#0e0809] shadow-[0_20px_60px_rgba(0,0,0,0.85)]">
        <div className="flex items-center justify-between border-b border-[#2e1618] px-5 py-4">
          <div className="flex items-center gap-2.5">
            <ClipboardPaste className="h-5 w-5 text-[#e2b66d]" />
            <div>
              <h2 className="font-display text-base font-semibold text-[#f0e5d8]">
                Paste PoE 2 Item(s) via Ctrl+C
              </h2>
              <p className="text-xs text-[#9c8284]">
                Hover an item in Path of Exile 2, press Ctrl+C, and paste one or more items below.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded p-1.5 text-[#9c8284] transition hover:bg-[#1e0e10] hover:text-[#f0e5d8]"
            aria-label="Close modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4 p-5">
          <textarea
            value={rawText}
            onChange={(e) => setRawText(e.target.value)}
            rows={8}
            placeholder={`Item Class: Bows\nRarity: Rare\nStorm Song\nDualstring Bow\n--------\nPhysical Damage: 80-160 (augmented)\nAttacks per Second: 1.50\n...`}
            className="w-full rounded border border-[#3a1c1e] bg-[#070506] p-3 font-mono text-xs text-[#e6ddd4] placeholder:text-[#664f51] focus:border-[#8f2929] focus:outline-none"
          />

          {error && (
            <div className="rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-2 text-xs text-[#f2a7a7]">
              {error}
            </div>
          )}

          {parsed && parsed.length > 0 && (
            <div className="space-y-2.5 rounded border border-[#4a2023] bg-[#090607] p-3.5">
              <div className="flex items-center gap-1.5 text-xs font-medium text-[#e2b66d]">
                <Check className="h-4 w-4" />
                Deterministic Stats Computed ({parsed.length} item
                {parsed.length > 1 ? "s" : ""})
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                {parsed.map((item, idx) => (
                  <div
                    key={idx}
                    className="rounded border border-[#33181a] bg-[#12090a] p-3 text-xs"
                  >
                    <div className="font-semibold text-[#e2b66d]">
                      {item.name || item.base_type}
                    </div>
                    <div className="text-[#9e8688]">
                      {item.rarity} {item.base_type}{" "}
                      {item.item_level ? `• iLvl ${item.item_level}` : ""}
                    </div>
                    {item.dps && (
                      <div className="mt-2 grid grid-cols-2 gap-1 font-mono text-[11px] text-[#e6ddd4]">
                        <div>Total DPS: {item.dps.total_dps}</div>
                        <div>pDPS: {item.dps.physical_dps}</div>
                        <div>eDPS: {item.dps.elemental_dps}</div>
                        <div>APS: {item.dps.attacks_per_second}</div>
                      </div>
                    )}
                    {item.resistances && (
                      <div className="mt-1.5 font-mono text-[11px] text-[#e2b66d]">
                        Total Ele Res: {item.resistances.total_elemental_res ?? 0}%
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2.5">
            <button
              type="button"
              onClick={handlePreview}
              disabled={loading || !rawText.trim()}
              className="inline-flex items-center gap-1.5 rounded border border-[#4a2023] bg-[#1a0d0f] px-3.5 py-2 text-xs font-medium text-[#e2b66d] transition hover:border-[#8f2929] disabled:opacity-50"
            >
              <Calculator className="h-3.5 w-3.5" />
              {loading ? "Calculating..." : "Preview Exact DPS & Stats"}
            </button>
            <button
              type="button"
              onClick={handleInsert}
              disabled={!rawText.trim()}
              className="inline-flex items-center gap-1.5 rounded bg-gradient-to-r from-[#8f2424] to-[#b53333] px-4 py-2 text-xs font-semibold text-white shadow-[0_0_14px_rgba(181,51,51,0.35)] transition hover:brightness-110 disabled:opacity-50"
            >
              Insert into Chat
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
