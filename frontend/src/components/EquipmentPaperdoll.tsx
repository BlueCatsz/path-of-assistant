"use client";

import { createContext, useContext, useEffect, useRef, useState } from "react";
import { GripVertical, Loader2, Shield, Sparkles } from "lucide-react";
import { AttachedBuildElement, ItemRating, MobalyticsItem, rateEquippedItems } from "@/lib/api";
import ItemRatingPopover, { ratingColors } from "./ItemRatingPopover";
import { DRAG_MIME } from "./MobalyticsPanel";

interface EquipmentPaperdollProps {
  items: MobalyticsItem[];
  sessionId: string | null;
  onSelectElement: (el: AttachedBuildElement) => void;
}

function makeItemElement(item: MobalyticsItem): AttachedBuildElement {
  return {
    kind: "item",
    name: item.name,
    subtitle: `${item.slot_label}${item.is_unique ? " • Unique" : ""}`,
    icon_url: item.icon_url,
    data: item as unknown as Record<string, unknown>,
  };
}

function rarityBorder(item?: MobalyticsItem): string {
  if (!item) return "border-[#2a232d]/80 bg-[#0d0a0f]/70";
  if (item.is_unique) {
    return "border-[#c96a2b] bg-gradient-to-b from-[#23140b] to-[#110a07] shadow-[inset_0_0_24px_rgba(201,106,43,0.18)] hover:border-[#f08b43]";
  }
  if (item.slot.startsWith("flask") || item.slot.startsWith("charm")) {
    return "border-[#5d68b8] bg-gradient-to-b from-[#131424] to-[#0a0a12] shadow-[inset_0_0_20px_rgba(93,104,184,0.16)] hover:border-[#8592f0]";
  }
  return "border-[#d4b24c]/85 bg-gradient-to-b from-[#1d180e] to-[#0e0c09] shadow-[inset_0_0_24px_rgba(212,178,76,0.14)] hover:border-[#f3d46d]";
}

const NO_RATINGS: Record<string, ItemRating> = {};
const RatingsContext = createContext(NO_RATINGS);

interface SlotBoxProps {
  item?: MobalyticsItem;
  label: string;
  className?: string;
  imgClass?: string;
  onSelect: (el: AttachedBuildElement) => void;
  onHover: (item: MobalyticsItem | null, box?: DOMRect) => void;
}

function SlotBox({
  item,
  label,
  className = "",
  imgClass = "max-h-[82%] max-w-[82%]",
  onSelect,
  onHover,
}: SlotBoxProps) {
  const ratings = useContext(RatingsContext);
  const rating = item ? ratings[item.slot]?.rating : null;
  const handleDragStart = (e: React.DragEvent) => {
    if (!item) return;
    e.dataTransfer.setData(DRAG_MIME, JSON.stringify(makeItemElement(item)));
    e.dataTransfer.effectAllowed = "copy";
  };

  return (
    <div
      draggable={Boolean(item)}
      onDragStart={handleDragStart}
      onClick={() => item && onSelect(makeItemElement(item))}
      onMouseEnter={(e) => onHover(item || null, e.currentTarget.getBoundingClientRect())}
      onMouseLeave={() => onHover(null)}
      className={`group relative flex flex-col items-center justify-center rounded-sm border transition ${rarityBorder(
        item
      )} ${item ? "cursor-grab active:cursor-grabbing" : "opacity-55"} ${className}`}
    >
      {rating && (
        <span
          className="pointer-events-none absolute -top-2 left-1/2 z-20 -translate-x-1/2 whitespace-nowrap rounded-full px-1.5 py-px text-[8px] font-bold uppercase tracking-wide"
          style={ratingColors(rating)}
        >
          {rating}
        </span>
      )}
      {item ? (
        <>
          <GripVertical className="pointer-events-none absolute right-1 top-1 h-3 w-3 text-white/30 opacity-0 transition group-hover:opacity-100" />
          {item.icon_url ? (
            <img
              src={item.icon_url}
              alt={item.name}
              className={`object-contain drop-shadow-[0_4px_12px_rgba(0,0,0,0.85)] ${imgClass}`}
              loading="lazy"
            />
          ) : (
            <Shield className="h-7 w-7 text-[#786062]" />
          )}
          <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 via-black/60 to-transparent px-1.5 pb-1 pt-3 text-center">
            <div
              className={`truncate text-[10px] font-semibold leading-tight ${
                item.is_unique ? "text-[#f29f4b]" : "text-[#f2de9b]"
              }`}
            >
              {item.name}
            </div>
          </div>
        </>
      ) : (
        <span className="text-[10px] text-[#5e515c]">{label}</span>
      )}
    </div>
  );
}

export default function EquipmentPaperdoll({
  items,
  sessionId,
  onSelectElement,
}: EquipmentPaperdollProps) {
  const [hovered, setHoveredItem] = useState<MobalyticsItem | null>(null);
  const [hoveredBox, setHoveredBox] = useState<DOMRect | null>(null);
  const [ratings, setRatings] = useState(NO_RATINGS);
  const [rating, setRating] = useState(false);
  const [ratingError, setRatingError] = useState<string | null>(null);
  const requestRef = useRef(0);

  const setHovered = (item: MobalyticsItem | null, box?: DOMRect) => {
    setHoveredItem(item);
    setHoveredBox(box ?? null);
  };

  // Ratings belong to one build: forget them (and any answer still on its way) when it changes
  useEffect(() => {
    requestRef.current += 1;
    setRatings(NO_RATINGS);
    setRating(false);
    setRatingError(null);
  }, [items, sessionId]);

  const rateItems = async () => {
    if (!sessionId) return;
    const request = ++requestRef.current;
    setRating(true);
    setRatingError(null);
    try {
      const rated = await rateEquippedItems(sessionId);
      if (request === requestRef.current) setRatings(Object.fromEntries(rated.map((r) => [r.slot, r])));
    } catch (err) {
      if (request === requestRef.current) {
        setRatingError(err instanceof Error ? err.message : "Could not rate the items.");
      }
    } finally {
      if (request === requestRef.current) setRating(false);
    }
  };

  const hoveredRating = hovered ? ratings[hovered.slot] : undefined;

  // Rune mods are also among `modifiers`; older imports hold a "Rune: <name>" line per rune there instead
  const hoveredRuneMods = hovered?.rune_mods ?? [];
  const legacyRunes = (hovered?.modifiers ?? [])
    .filter((m) => m.startsWith("Rune:"))
    .map((m) => m.slice(5).trim());
  const hoveredRunes = hovered?.runes?.length ? hovered.runes : legacyRunes;
  const runeModsLeft = [...hoveredRuneMods];
  const hoveredMods = (hovered?.modifiers ?? []).filter((m) => {
    if (m.startsWith("Rune:")) return false;
    const at = runeModsLeft.indexOf(m);
    if (at === -1) return true;
    runeModsLeft.splice(at, 1);
    return false;
  });

  const bySlot: Record<string, MobalyticsItem> = {};
  for (const it of items) {
    bySlot[it.slot] = it;
  }

  return (
    <RatingsContext.Provider value={ratings}>
    <div className="flex flex-col items-center py-4 [overflow-anchor:none]">
      <div className="mb-3 flex flex-wrap items-center justify-center gap-2.5 text-xs text-[#9c8985]">
        <span>
          <span className="text-[#dfba78]">Drag</span> or <span className="text-[#dfba78]">click</span>{" "}
          any gear piece to ask Assistant about its role, synergies, or upgrades.
        </span>
        <button
          type="button"
          onClick={() => void rateItems()}
          disabled={rating || !sessionId}
          className="inline-flex items-center gap-1.5 rounded border border-[#5c4527] bg-[#18110a] px-2.5 py-1 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78] disabled:opacity-50"
          title="Rate every equipped item with your installed Path of Building 2"
        >
          {rating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
          Rate my items
        </button>
      </div>
      {ratingError && (
        <div className="mb-3 max-w-xl rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-1.5 text-xs text-[#f2a7a7]">
          {ratingError}
        </div>
      )}

      {/* Authentic PoE 2 Character Equipment Paperdoll */}
      <div className="w-full overflow-x-auto pb-1">
        <div className="relative mx-auto w-fit rounded-xl border border-[#2c1517] bg-[#0b080c]/90 p-5 shadow-[0_16px_50px_rgba(0,0,0,0.75)]">
        {/* Upper Gear Grid */}
        <div className="grid grid-cols-[104px_52px_118px_52px_104px] grid-rows-[92px_60px_88px_50px] gap-2">
          {/* Main Hand (col 1, rows 1-2) */}
          <SlotBox
            item={bySlot.mainHand}
            label="Main Hand"
            className="col-start-1 row-start-1 row-span-2"
            onSelect={onSelectElement}
            onHover={setHovered}
          />

          {/* Helmet (col 3, row 1) */}
          <SlotBox
            item={bySlot.helmet}
            label="Helmet"
            className="col-start-3 row-start-1"
            onSelect={onSelectElement}
            onHover={setHovered}
          />

          {/* Off Hand (col 5, rows 1-2) */}
          <SlotBox
            item={bySlot.offHand}
            label="Off Hand"
            className="col-start-5 row-start-1 row-span-2"
            onSelect={onSelectElement}
            onHover={setHovered}
          />

          {/* Left Ring (col 2, row 2) */}
          <SlotBox
            item={bySlot.leftRing}
            label="Ring"
            className="col-start-2 row-start-2"
            onSelect={onSelectElement}
            onHover={setHovered}
          />

          {/* Body Armour (col 3, rows 2-3) */}
          <SlotBox
            item={bySlot.body}
            label="Body Armour"
            className="col-start-3 row-start-2 row-span-2"
            onSelect={onSelectElement}
            onHover={setHovered}
          />

          {/* Amulet (col 4, row 1 bottom-aligned) */}
          <div className="col-start-4 row-start-1 flex items-end">
            <SlotBox
              item={bySlot.amulet}
              label="Amulet"
              className="h-[58px] w-full"
              onSelect={onSelectElement}
              onHover={setHovered}
            />
          </div>

          {/* Right Ring (col 4, row 2) */}
          <SlotBox
            item={bySlot.rightRing}
            label="Ring"
            className="col-start-4 row-start-2"
            onSelect={onSelectElement}
            onHover={setHovered}
          />

          {/* Gloves (col 1-2 right-aligned, row 3) */}
          <div className="col-start-1 col-span-2 row-start-3 flex justify-end">
            <SlotBox
              item={bySlot.gloves}
              label="Gloves"
              className="h-full w-[112px]"
              onSelect={onSelectElement}
              onHover={setHovered}
            />
          </div>

          {/* Boots (col 4-5 left-aligned, row 3) */}
          <div className="col-start-4 col-span-2 row-start-3 flex justify-start">
            <SlotBox
              item={bySlot.boots}
              label="Boots"
              className="h-full w-[112px]"
              onSelect={onSelectElement}
              onHover={setHovered}
            />
          </div>

          {/* Belt (col 3, row 4) */}
          <SlotBox
            item={bySlot.belt}
            label="Belt"
            className="col-start-3 row-start-4"
            onSelect={onSelectElement}
            onHover={setHovered}
          />
        </div>

        {/* Bottom Flasks & Charms Row */}
        <div className="mt-4 flex items-end justify-center gap-2.5 border-t border-[#241316] pt-4">
          <SlotBox
            item={bySlot.flask1}
            label="Flask 1"
            className="h-[88px] w-[54px]"
            onSelect={onSelectElement}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.charm1}
            label="Charm 1"
            className="h-[54px] w-[54px]"
            onSelect={onSelectElement}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.charm2}
            label="Charm 2"
            className="h-[54px] w-[54px]"
            onSelect={onSelectElement}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.charm3}
            label="Charm 3"
            className="h-[54px] w-[54px]"
            onSelect={onSelectElement}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.flask2}
            label="Flask 2"
            className="h-[88px] w-[54px]"
            onSelect={onSelectElement}
            onHover={setHovered}
          />
        </div>
        </div>
      </div>

      {/* Live Hover Stat Inspector Strip (fixed height prevents scroll-bottom hover jitter) */}
      <div className="mt-3 h-[120px] w-full max-w-[560px] overflow-y-auto rounded-lg border border-[#33181a] bg-[#0e0809]/95 px-4 py-2.5 text-xs">
        {hovered ? (
          <div>
            <div className="flex items-center justify-between gap-2">
              <span
                className={`truncate font-display text-sm font-semibold ${
                  hovered.is_unique ? "text-[#f29f4b]" : "text-[#e2b66d]"
                }`}
              >
                {hovered.name}
              </span>
              <span className="shrink-0 rounded border border-[#3a1c1e] bg-[#160b0c] px-2 py-0.5 text-[10px] text-[#b59d9e]">
                {hovered.slot_label} • {hovered.rarity}
              </span>
            </div>
            {hovered.stats.length > 0 && (
              <div className="mt-1 line-clamp-2 text-[11px] text-[#cfc3bc]">
                {hovered.stats.join("  •  ")}
              </div>
            )}
            {hoveredMods.length > 0 && (
              <div className="mt-1 line-clamp-2 text-[11px] text-[#9ec4e6]">
                {hoveredMods.slice(0, 4).join("  •  ")}
              </div>
            )}
            {hoveredRunes.length > 0 && (
              <div className="mt-1 line-clamp-2 text-[11px] text-[#c9a3e6]">
                Runes: {hoveredRunes.join(", ")}
                {hoveredRuneMods.length > 0 && ` → ${hoveredRuneMods.join("  •  ")}`}
              </div>
            )}
          </div>
        ) : (
          <div className="flex h-full items-center justify-center text-[#7c6a66]">
            Hover an item to inspect its stats, or drag / click it to ask in chat.
          </div>
        )}
      </div>
      {hoveredRating && hoveredBox && <ItemRatingPopover item={hoveredRating} box={hoveredBox} />}
    </div>
    </RatingsContext.Provider>
  );
}
