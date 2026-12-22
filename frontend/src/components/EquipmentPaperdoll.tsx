"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { BookOpen, GripVertical, Loader2, Shield, Sparkles, TrendingUp, X } from "lucide-react";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import {
  AttachedBuildElement,
  BuildGuide,
  ItemRating,
  MobalyticsItem,
  deleteBuildGuide,
  getBuildGuide,
  rateEquippedItems,
  setBuildGuideStage,
  uploadBuildGuide,
} from "@/lib/api";
import ItemAdvicePopover from "./ItemAdvicePopover";
import ProgressModal from "./ProgressModal";
import ItemHoverCard, { RuneSocketPip, ratingColors, splitMods } from "./ItemHoverCard";
import { DRAG_MIME } from "./MobalyticsPanel";

interface EquipmentPaperdollProps {
  items: MobalyticsItem[];
  /** Weapons of weapon sets 2 and 3 */
  swapItems?: MobalyticsItem[];
  /** The weapon set PoB2 calculates with; missing in builds imported before it was read */
  activeWeaponSet?: number;
  sessionId: string | null;
  variantIdx: number;
  onSelectElement: (el: AttachedBuildElement) => void;
  /** The build comes from PoB2 on this PC, so its numbers are saved at each refresh */
  hasProgress?: boolean;
}

/** Slot ids of weapon sets 1, 2 and 3: mainHand, mainHandSwap, mainHandSet3 */
const WEAPON_SETS = [
  { set: 1, suffix: "", label: "I" },
  { set: 2, suffix: "Swap", label: "II" },
  { set: 3, suffix: "Set3", label: "III" },
];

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
/** Slot whose advice is open */
const SelectedContext = createContext<string | null>(null);
const LocNameContext = createContext<(name: string) => string>((n) => n);

/** The part of a stage name that tells the stages apart: "lvl 28-40 - My guide" -> "lvl 28-40" */
function stageLabels(stages: string[]): string[] {
  const short = stages.map((name) => name.split(" - ")[0].trim());
  return new Set(short).size === stages.length && short.every(Boolean) ? short : stages;
}

interface SlotBoxProps {
  item?: MobalyticsItem;
  label: string;
  className?: string;
  imgClass?: string;
  onSelect: (clicked: { item: MobalyticsItem; box: DOMRect }) => void;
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
  const locName = useContext(LocNameContext);
  const { ts } = useI18n();
  const rating = item ? ratings[item.slot]?.rating : null;
  const selected = useContext(SelectedContext) === item?.slot;
  const socketInfo = item ? splitMods(item) : null;
  const handleDragStart = (e: React.DragEvent) => {
    if (!item) return;
    e.dataTransfer.setData(DRAG_MIME, JSON.stringify(makeItemElement(item)));
    e.dataTransfer.effectAllowed = "copy";
    onHover(null); // the card would cover the chat it is dragged to
  };

  return (
    <div
      draggable={Boolean(item)}
      onDragStart={handleDragStart}
      onClick={(e) => item && onSelect({ item, box: e.currentTarget.getBoundingClientRect() })}
      onMouseEnter={(e) => onHover(item || null, e.currentTarget.getBoundingClientRect())}
      onMouseLeave={() => onHover(null)}
      className={`group relative flex flex-col items-center justify-center rounded-sm border transition ${rarityBorder(
        item
      )} ${item ? "cursor-pointer active:cursor-grabbing" : "opacity-55"} ${
        item && selected ? "ring-2 ring-[#f3d46d]" : ""
      } ${className}`}
    >
      {rating && (
        <span
          className="pointer-events-none absolute -top-2 left-1/2 z-20 -translate-x-1/2 whitespace-nowrap rounded-full px-1.5 py-px text-[8px] font-bold uppercase tracking-wide"
          style={ratingColors(rating)}
        >
          {ts(rating)}
        </span>
      )}
      {item ? (
        <>
          {socketInfo && socketInfo.totalSockets > 0 && (
            <div className="pointer-events-none absolute left-1.5 top-1.5 z-10 flex flex-col gap-1">
              {Array.from({ length: Math.min(socketInfo.totalSockets, 4) }).map((_, idx) => {
                const filled = idx < socketInfo.filledSockets;
                return (
                  <RuneSocketPip
                    key={idx}
                    rune={filled ? locName(socketInfo.runes[idx] ?? "") : undefined}
                    accentOf={filled ? socketInfo.runes[idx] : undefined}
                    filled={filled}
                    size="sm"
                  />
                );
              })}
            </div>
          )}
          <GripVertical className="pointer-events-none absolute right-1 top-1 h-3 w-3 text-white/30 opacity-0 transition group-hover:opacity-100" />
          {item.icon_url ? (
            <img
              src={item.icon_url}
              alt={locName(item.name)}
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
              {locName(item.name)}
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
  swapItems,
  activeWeaponSet,
  sessionId,
  variantIdx,
  onSelectElement,
  hasProgress,
}: EquipmentPaperdollProps) {
  const [progressOpen, setProgressOpen] = useState(false);
  const { t, ts } = useI18n();
  const [hovered, setHoveredItem] = useState<MobalyticsItem | null>(null);
  const [hoveredBox, setHoveredBox] = useState<DOMRect | null>(null);
  const [ratings, setRatings] = useState(NO_RATINGS);
  const [rating, setRating] = useState(false);
  const [ratingError, setRatingError] = useState<string | null>(null);
  const requestRef = useRef(0);
  const [advised, setAdvised] = useState<{ item: MobalyticsItem; box: DOMRect } | null>(null);
  const boardRef = useRef<HTMLDivElement | null>(null);
  const [guide, setGuide] = useState<BuildGuide | null>(null);
  const [guideBusy, setGuideBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);
  // The weapon set the player picked; until then the one PoB2 uses, or the first with weapons
  const [pickedSet, setPickedSet] = useState<number | null>(null);
  const closeAdvice = useCallback(() => setAdvised(null), []);

  useEffect(() => {
    let current = true;
    setAdvised(null);
    setPickedSet(null);
    setGuide(null);
    if (sessionId) {
      getBuildGuide(sessionId, variantIdx)
        .then((found) => current && setGuide(found))
        .catch(() => {});
    }
    return () => {
      current = false;
    };
  }, [items, sessionId, variantIdx]);

  const changeGuide = async (change: (sid: string) => Promise<BuildGuide | null>) => {
    if (!sessionId || guideBusy) return;
    setGuideBusy(true);
    setRatingError(null);
    try {
      const changed = await change(sessionId);
      setGuide(changed && variantIdx > 0 ? await getBuildGuide(sessionId, variantIdx) : changed);
    } catch (err) {
      setRatingError(errorText("err.guide", err));
    } finally {
      setGuideBusy(false);
    }
  };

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
        setRatingError(errorText("err.rate", err));
      }
    } finally {
      if (request === requestRef.current) setRating(false);
    }
  };

  const bySlot: Record<string, MobalyticsItem> = {};
  for (const it of [...items, ...(swapItems ?? [])]) {
    bySlot[it.slot] = it;
  }
  const filledSets = WEAPON_SETS.filter(({ suffix }) => bySlot[`mainHand${suffix}`] || bySlot[`offHand${suffix}`]);
  const shownSet =
    WEAPON_SETS.find(({ set }) => set === pickedSet) ??
    filledSets.find(({ set }) => set === activeWeaponSet) ??
    filledSets[0] ??
    WEAPON_SETS[0];
  const weaponSetOf = (slot: string) => WEAPON_SETS.find(({ suffix }) => new RegExp(`^(main|off)Hand${suffix}$`).test(slot))?.set;
  const advisedSet = advised ? weaponSetOf(advised.item.slot) : undefined;

  const allItemNames = useMemo(
    () => [...items, ...(swapItems ?? [])].flatMap((it) => [it.name, ...splitMods(it).runes]).filter(Boolean),
    [items, swapItems]
  );
  const { locName } = useLocalizedGameTexts(allItemNames, []);

  return (
    <RatingsContext.Provider value={ratings}>
    <SelectedContext.Provider value={advised?.item.slot ?? null}>
    <LocNameContext.Provider value={locName}>
    <div className="flex flex-col items-center py-1.5 [overflow-anchor:none]">
      <div className="mb-2 flex flex-wrap items-center justify-center gap-2 text-[11px] text-[#9c8985]">
        <span>{t("equip.hint")}</span>
        <button
          type="button"
          onClick={() => void rateItems()}
          disabled={rating || !sessionId}
          className="inline-flex items-center gap-1 rounded border border-[#5c4527] bg-[#18110a] px-2 py-0.5 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78] disabled:opacity-50"
          title={t("equip.rate_tip")}
        >
          {rating ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
          {t("equip.rate")}
        </button>
        <input
          ref={fileRef}
          type="file"
          accept=".build,.zip,.json"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void changeGuide((sid) => uploadBuildGuide(sid, file));
          }}
        />
        {guide ? (
          <span className="inline-flex max-w-full items-center gap-1.5 rounded border border-[#33241a] px-2 py-1 text-[11px]">
            <BookOpen className="h-3.5 w-3.5 shrink-0 text-[#dfba78]" />
            {guide.stages.length > 1 ? (
              <select
                value={guide.stage}
                disabled={guideBusy}
                onChange={(e) => {
                  const stage = Number(e.target.value);
                  void changeGuide((sid) => setBuildGuideStage(sid, stage));
                }}
                aria-label={t("equip.guide_stage")}
                title={guide.stages[guide.stage] ?? guide.name}
                className="max-w-[180px] bg-[#0b080c] text-[#d9cdbf] focus:outline-none"
              >
                {stageLabels(guide.stages).map((name, i) => (
                  <option key={i} value={i}>
                    {name}
                  </option>
                ))}
              </select>
            ) : (
              <span className="max-w-[180px] truncate" title={guide.description || guide.name}>
                {guide.name}
              </span>
            )}
            <button
              type="button"
              disabled={guideBusy}
              onClick={() => void changeGuide(deleteBuildGuide)}
              aria-label={t("equip.remove_guide")}
              title={t("equip.remove_guide")}
              className="hover:text-[#f3e9dc]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </span>
        ) : (
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            disabled={guideBusy || !sessionId}
            className="inline-flex items-center gap-1 rounded border border-[#5c4527] bg-[#18110a] px-2 py-0.5 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78] disabled:opacity-50"
            title={t("equip.add_guide_tip")}
          >
            {guideBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <BookOpen className="h-3 w-3" />}
            {t("equip.add_guide")}
          </button>
        )}
        {hasProgress && sessionId && (
          <button
            type="button"
            onClick={() => setProgressOpen(true)}
            className="inline-flex items-center gap-1 rounded border border-[#5c4527] bg-[#18110a] px-2 py-0.5 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78]"
            title={t("progress.title")}
          >
            <TrendingUp className="h-3 w-3" />
            {t("progress.button")}
          </button>
        )}
        {progressOpen && sessionId && <ProgressModal sessionId={sessionId} onClose={() => setProgressOpen(false)} />}
      </div>
      {ratingError && (
        <div className="mb-2 max-w-xl rounded border border-[#8f2929]/60 bg-[#240d0f] px-3 py-1 text-xs text-[#f2a7a7]">
          {ratingError}
        </div>
      )}

      {/* Authentic PoE 2 Character Equipment Paperdoll */}
      <div className="w-full overflow-x-auto pb-0.5">
        <div ref={boardRef} className="relative mx-auto w-fit rounded-xl border border-[#2c1517] bg-[#0b080c]/90 px-4 py-3 shadow-[0_16px_50px_rgba(0,0,0,0.75)]">
        {filledSets.some(({ set }) => set > 1) && (
          <div className="mb-2 flex items-center gap-1.5 text-[11px] text-[#9c8985]" role="group" aria-label={t("equip.weapon_set")}>
            <span className="mr-0.5">{t("equip.weapon_set")}</span>
            {WEAPON_SETS.filter((s) => s.set < 3 || filledSets.includes(s)).map(({ set, label }) => (
              <button
                key={set}
                type="button"
                aria-pressed={set === shownSet.set}
                onClick={() => {
                  setPickedSet(set);
                  setAdvised(null);
                }}
                title={`${t("equip.show_set", { n: set })}${set === activeWeaponSet ? ` (${t("equip.active_set")})` : ""}`}
                className={`min-w-7 rounded border px-2 py-0.5 font-semibold transition ${
                  set === shownSet.set
                    ? "border-[#dfba78] bg-[#1e130b] text-[#f3dca4]"
                    : "border-[#33241a] hover:border-[#7a5828] hover:text-[#f3e9dc]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {/* Upper Gear Grid */}
        <div className="grid grid-cols-[96px_48px_112px_48px_96px] grid-rows-[80px_54px_76px_44px] gap-1.5">
          {/* Main Hand (col 1, rows 1-2) */}
          <SlotBox
            item={bySlot[`mainHand${shownSet.suffix}`]}
            label={ts("Main Hand")}
            className="col-start-1 row-start-1 row-span-2"
            onSelect={setAdvised}
            onHover={setHovered}
          />

          {/* Helmet (col 3, row 1) */}
          <SlotBox
            item={bySlot.helmet}
            label={ts("Helmet")}
            className="col-start-3 row-start-1"
            onSelect={setAdvised}
            onHover={setHovered}
          />

          {/* Off Hand (col 5, rows 1-2) */}
          <SlotBox
            item={bySlot[`offHand${shownSet.suffix}`]}
            label={ts("Off Hand")}
            className="col-start-5 row-start-1 row-span-2"
            onSelect={setAdvised}
            onHover={setHovered}
          />

          {/* Left Ring (col 2, row 2) */}
          <SlotBox
            item={bySlot.leftRing}
            label={ts("Ring")}
            className="col-start-2 row-start-2"
            onSelect={setAdvised}
            onHover={setHovered}
          />

          {/* Body Armour (col 3, rows 2-3) */}
          <SlotBox
            item={bySlot.body}
            label={ts("Body Armour")}
            className="col-start-3 row-start-2 row-span-2"
            onSelect={setAdvised}
            onHover={setHovered}
          />

          {/* Amulet (col 4, row 1 bottom-aligned) */}
          <div className="col-start-4 row-start-1 flex items-end">
            <SlotBox
              item={bySlot.amulet}
              label={ts("Amulet")}
              className="h-[50px] w-full"
              onSelect={setAdvised}
              onHover={setHovered}
            />
          </div>

          {/* Right Ring (col 4, row 2) */}
          <SlotBox
            item={bySlot.rightRing}
            label={ts("Ring")}
            className="col-start-4 row-start-2"
            onSelect={setAdvised}
            onHover={setHovered}
          />

          {/* Gloves (col 1-2 right-aligned, row 3) */}
          <div className="col-start-1 col-span-2 row-start-3 flex justify-end">
            <SlotBox
              item={bySlot.gloves}
              label={ts("Gloves")}
              className="h-full w-[104px]"
              onSelect={setAdvised}
              onHover={setHovered}
            />
          </div>

          {/* Boots (col 4-5 left-aligned, row 3) */}
          <div className="col-start-4 col-span-2 row-start-3 flex justify-start">
            <SlotBox
              item={bySlot.boots}
              label={ts("Boots")}
              className="h-full w-[104px]"
              onSelect={setAdvised}
              onHover={setHovered}
            />
          </div>

          {/* Belt (col 3, row 4) */}
          <SlotBox
            item={bySlot.belt}
            label={ts("Belt")}
            className="col-start-3 row-start-4"
            onSelect={setAdvised}
            onHover={setHovered}
          />
        </div>

        {/* Bottom Flasks & Charms Row */}
        <div className="mt-2.5 flex items-end justify-center gap-2 border-t border-[#241316] pt-2.5">
          <SlotBox
            item={bySlot.flask1}
            label={ts("Flask 1")}
            className="h-[72px] w-[48px]"
            onSelect={setAdvised}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.charm1}
            label={ts("Charm 1")}
            className="h-[46px] w-[48px]"
            onSelect={setAdvised}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.charm2}
            label={ts("Charm 2")}
            className="h-[46px] w-[48px]"
            onSelect={setAdvised}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.charm3}
            label={ts("Charm 3")}
            className="h-[46px] w-[48px]"
            onSelect={setAdvised}
            onHover={setHovered}
          />
          <SlotBox
            item={bySlot.flask2}
            label={ts("Flask 2")}
            className="h-[72px] w-[48px]"
            onSelect={setAdvised}
            onHover={setHovered}
          />
        </div>
        </div>
      </div>

      {!advised && hovered && hoveredBox && (
        <ItemHoverCard
          item={hovered}
          rating={ratings[hovered.slot]}
          box={hoveredBox}
          board={boardRef.current?.getBoundingClientRect()}
        />
      )}
      {advised && (
        <ItemAdvicePopover
          key={advised.item.slot}
          item={advised.item}
          rating={ratings[advised.item.slot]}
          box={advised.box}
          board={boardRef.current?.getBoundingClientRect()}
          sessionId={sessionId}
          guide={guide?.slots[advised.item.slot]}
          swapGuide={guide?.slots[`${advised.item.slot}Swap`]}
          inactiveSet={Boolean(activeWeaponSet && advisedSet && advisedSet !== activeWeaponSet)}
          onAsk={() => {
            onSelectElement(makeItemElement(advised.item));
            setAdvised(null);
          }}
          onClose={closeAdvice}
        />
      )}
    </div>
    </LocNameContext.Provider>
    </SelectedContext.Provider>
    </RatingsContext.Provider>
  );
}
