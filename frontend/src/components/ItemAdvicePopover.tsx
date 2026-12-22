"use client";

import { ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { AlertTriangle, Check, Copy, ExternalLink, Loader2, MessageSquare, Minus, Search, ShieldCheck, Sparkles, X } from "lucide-react";
import {
  FindBestLiveItem,
  FindBestLiveResult,
  GuideSlot,
  ItemRating,
  ItemUpgrade,
  MobalyticsItem,
  PobTradeQueryResult,
  findBestLiveUpgrade,
  findItemUpgrade,
  generatePobTradeQuery,
  openTradeLink,
} from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import { type MessageKey, errorText } from "@/lib/translate";
import { CARD_MARGIN, CARD_WIDTH, cardLeft, ratingColors } from "./ItemHoverCard";

const BUDGET_STORAGE_KEY = "poa_upgrade_budget";

const WEIGHT_PRESETS = [
  { id: "TotalDPS:1.0,TotalEHP:0.5", label: "DPS + EHP" },
  { id: "TotalDPS:1.0", label: "Pure DPS" },
  { id: "TotalEHP:1.0,TotalDPS:0.3", label: "Pure EHP" },
];

/** Slots PoB2 can calculate an upgrade for (not flasks and charms) */
const CALCULATED_SLOTS = new Set([
  "mainHand",
  "offHand",
  "mainHandSwap",
  "offHandSwap",
  "mainHandSet3",
  "offHandSet3",
  "helmet",
  "body",
  "gloves",
  "boots",
  "amulet",
  "belt",
  "leftRing",
  "rightRing",
  "extraRing",
]);

/** Translates mod lines that the server joined with " / ". */
const joinedLines = (locStat: (line: string) => string) => (text: string) =>
  text.split(" / ").map(locStat).join(" / ");

function readSavedBudget(): { amount: string; currency: string } {
  try {
    const raw = window.localStorage.getItem(BUDGET_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        amount: typeof parsed?.amount === "string" ? parsed.amount : "",
        currency: typeof parsed?.currency === "string" ? parsed.currency : "divine",
      };
    }
  } catch {
    // ignore storage errors
  }
  return { amount: "", currency: "divine" };
}

function Card({ title, tone = "", children }: { title: ReactNode; tone?: string; children: ReactNode }) {
  return (
    <section className={`rounded-lg border bg-[#0f0b0a] px-3.5 py-3 ${tone || "border-[#33211b]"}`}>
      <h3 className={`mb-2 text-[12px] font-semibold ${tone ? "text-[#86d996]" : "text-[#a5928c]"}`}>{title}</h3>
      {children}
    </section>
  );
}

function RatingBreakdownCard({ rating }: { rating: ItemRating }) {
  return (
    <Card
      title={
        <span className="flex items-center justify-between gap-2">
          <span className="text-[#d9cdbf]">Why this rating</span>
          {rating.rating && (
            <span className="rounded-full px-2 py-0.5 text-[10px] font-bold" style={ratingColors(rating.rating)}>
              {rating.rating}
            </span>
          )}
        </span>
      }
    >
      {rating.reasons.length > 0 && (
        <div className="mb-2 space-y-0.5 text-[11px] text-[#c3b092]">
          {rating.reasons.map((r) => (
            <div key={r}>{r}</div>
          ))}
        </div>
      )}
      {rating.mods.length > 0 && (
        <div className="mb-2 space-y-0.5 border-t border-[#2a1d17] pt-1.5 text-[11px]">
          {rating.mods.map((mod, i) => (
            <div key={i} className="flex gap-2 text-[#e8dcc8]">
              <span
                className="w-16 shrink-0 font-bold"
                style={{ color: mod.type === "Prefix" ? "#e2b35c" : mod.type ? "#7fb6e6" : "#8a7a5a" }}
              >
                {mod.type ? `${mod.type} T${mod.tier}` : "No tier"}
              </span>
              <span className="min-w-0">{mod.lines.join(" / ")}</span>
            </div>
          ))}
        </div>
      )}
      {rating.impact && rating.impact.length > 0 && (
        <div className="border-t border-[#2a1d17] pt-1.5 text-[11px]">
          <span className="font-semibold text-[#e58a6a]">If removed (PoB2): </span>
          <span className="inline-flex flex-wrap gap-x-2 text-[#a99577]">
            {rating.impact.map((c) => (
              <span key={c.label}>
                {c.label}{" "}
                <strong className={c.text.startsWith("-") ? "text-[#ef8f72]" : "text-[#86d996]"}>{c.text}</strong>
              </span>
            ))}
          </span>
        </div>
      )}
    </Card>
  );
}

function ReplaceCard({ upgrade }: { upgrade: ItemUpgrade }) {
  const { lang, t, ts } = useI18n();
  // The advice can name a mod of a higher tier, which is not among the mods above
  const adviceLines: string[] = [];
  ts(upgrade.advice.text, (text) => {
    adviceLines.push(...text.split(" / "));
    return text;
  });
  const { locStat } = useLocalizedGameTexts([], [...upgrade.mods.flatMap((mod) => mod.lines), ...adviceLines]);
  const adviceText = ts(upgrade.advice.text, joinedLines(locStat));
  const linkKind = t(upgrade.trade_link_type === "pob2_weighted" ? "trade.pob2_weighted" : "trade.by_mods");
  return (
    <Card title={t("advice.replace")} tone="border-[#3f6b47]">
      <div className="mb-0.5 text-[#a5928c]">
        {t("advice.with_mods")}
      </div>
      {upgrade.mods.map((mod) => (
        <div key={mod.lines.join()}>{mod.lines.map(locStat).join(" / ")}</div>
      ))}
      {upgrade.res_warnings && upgrade.res_warnings.length > 0 && (
        <div className="mt-2 space-y-0.5 rounded border border-amber-700/50 bg-amber-950/30 px-2 py-1 text-[11px] text-amber-200">
          {upgrade.res_warnings.map((w) => (
            <div key={w} className="flex items-center gap-1">
              <AlertTriangle className="h-3 w-3 shrink-0" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}
      <div className="mt-2 space-y-0.5 border-t border-[#33211b] pt-2 text-xs">
        {upgrade.compare.map((row) => {
          const percent = / res$| %$/.test(row.label) ? "%" : "";
          return (
          <div key={row.label} className="flex justify-between gap-3">
            <span>{ts(row.label.replace(/ %$/, ""))}</span>
            <span className="tabular-nums">
              {row.now.toLocaleString(lang)}
              {percent} →{" "}
              <span className={`font-semibold ${row.target > row.now ? "text-[#86d996]" : "text-[#ef8f72]"}`}>
                {row.target.toLocaleString(lang)}
                {percent}
              </span>
            </span>
          </div>
          );
        })}
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs">
        {upgrade.trade_url && (
          <a
            href={upgrade.trade_url}
            onClick={(e) => void openTradeLink(e, upgrade.trade_url ?? undefined)}
            target="_blank"
            rel="noopener noreferrer"
            title={linkKind}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#6b5230] px-3 py-1.5 font-medium text-[#ecc987] transition hover:border-[#dfba78]"
          >
            {t("advice.find")}
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        )}
        <span
          className={upgrade.advice.action === "wait" ? "text-[#f0a35c]" : "text-[#a5928c]"}
          title={adviceText}
        >
          {upgrade.advice.action === "wait" ? t("advice.wait", { n: upgrade.advice.level ?? "" }) : t("advice.buy")}
        </span>
      </div>
      {upgrade.trade_url && <div className="mt-1.5 text-xs text-[#a5928c]">{linkKind}</div>}
      {upgrade.advice.action === "wait" && <div className="mt-1.5 text-xs text-[#a5928c]">{adviceText}</div>}
    </Card>
  );
}

function LiveItemRow({ item, primary = false }: { item: FindBestLiveItem; primary?: boolean }) {
  const [copied, setCopied] = useState(false);
  const breaks = [...(item.res_cap_breaks || []), ...(item.spirit_breaks || []), ...(item.attr_breaks || [])];
  const priceText = item.price_amount != null ? `${item.price_amount} ${item.price_currency}` : item.price_currency;
  const convertedText =
    item.price_in_budget_currency != null ? `≈ ${item.price_in_budget_currency} in your budget currency` : "";
  const dpsDiff = item.dps_after - item.dps_before;
  const ehpDiff = item.ehp_after - item.ehp_before;

  const copyWhisper = () => {
    if (!item.whisper) return;
    void copyText(item.whisper).then((ok) => {
      if (!ok) return;
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div className={`rounded border p-2 text-[11px] ${primary ? "border-[#3f6b47] bg-[#101812]" : "border-[#2f201b] bg-[#120c0b]"}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 font-semibold text-[#f3e4b2]">
          {item.name}
          {item.best_value && <span className="ml-1.5 text-[10px] font-medium text-[#86d996]">Best value</span>}
        </div>
        <span
          className="shrink-0 rounded bg-[#24170c] px-1.5 py-0.5 font-mono text-[10px] text-[#f2d291]"
          title={convertedText || undefined}
        >
          {priceText}
          {item.price_in_budget_currency != null ? ` (≈${item.price_in_budget_currency})` : ""}
        </span>
      </div>
      <div className="mt-1 flex flex-wrap gap-x-2.5 gap-y-0.5 tabular-nums text-[#cfc2b7]">
        <span>
          DPS{" "}
          <strong className={dpsDiff >= 0 ? "text-[#86d996]" : "text-[#ef8f72]"}>
            {dpsDiff >= 0 ? "+" : ""}{dpsDiff.toLocaleString("en-US")}
            {item.dps_pct !== undefined ? ` (${item.dps_pct >= 0 ? "+" : ""}${item.dps_pct}%)` : ""}
          </strong>
        </span>
        <span>
          EHP{" "}
          <strong className={ehpDiff >= 0 ? "text-[#86d996]" : "text-[#ef8f72]"}>
            {ehpDiff >= 0 ? "+" : ""}{ehpDiff.toLocaleString("en-US")}
            {item.ehp_pct !== undefined ? ` (${item.ehp_pct >= 0 ? "+" : ""}${item.ehp_pct}%)` : ""}
          </strong>
        </span>
        {item.gain_per_unit != null && (
          <span className="text-[#a5928c]">{item.gain_per_unit}/cur</span>
        )}
      </div>
      {primary && item.mods && item.mods.length > 0 && (
        <ul className="mt-1.5 space-y-0.5 border-t border-[#263829] pt-1 text-[10px] text-[#a7c4d9]">
          {item.mods.slice(0, 6).map((m, idx) => (
            <li key={idx} className="truncate" title={m}>{m}</li>
          ))}
        </ul>
      )}
      {item.marginal_warning && (
        <div className="mt-1 flex items-center gap-1 rounded border border-amber-700/50 bg-amber-950/30 px-1.5 py-0.5 text-[10px] text-amber-200">
          <AlertTriangle className="h-3 w-3 shrink-0" />
          <span>{item.marginal_warning}</span>
        </div>
      )}
      {breaks.length > 0 ? (
        <div className="mt-1 space-y-0.5 text-[10px] text-amber-300">
          {breaks.map((b) => (
            <div key={b} className="flex items-center gap-1">
              <AlertTriangle className="h-3 w-3 shrink-0" />
              <span>{b}</span>
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-1 flex items-center gap-1 text-[10px] text-emerald-400">
          <ShieldCheck className="h-3 w-3 shrink-0" />
          <span>Safe (Res / Spirit / Attr OK)</span>
        </div>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        <a
          href={item.direct_trade_url}
          onClick={(e) => void openTradeLink(e, item.direct_trade_url)}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 rounded border border-[#b58a42] bg-[#24170c] px-2 py-0.5 text-[10px] font-semibold text-[#f2d291] hover:border-[#ebd094]"
        >
          {primary ? "Buy this item" : "Open"}
          <ExternalLink className="h-2.5 w-2.5" />
        </a>
        {item.whisper && (
          <button
            type="button"
            onClick={copyWhisper}
            className="inline-flex items-center gap-1 rounded border border-[#3a2224] px-2 py-0.5 text-[10px] text-[#c9bcb0] hover:border-[#b58a42]"
          >
            {copied ? <Check className="h-2.5 w-2.5 text-emerald-400" /> : <Copy className="h-2.5 w-2.5" />}
            {copied ? "Copied" : "Whisper"}
          </button>
        )}
      </div>
    </div>
  );
}

export const HAVE: Record<"yes" | "partly" | "no" | "unknown", { icon: ReactNode; label: MessageKey }> = {
  yes: { icon: <Check className="h-3.5 w-3.5 shrink-0 text-[#86d996]" />, label: "have.yes" },
  partly: { icon: <Minus className="h-3.5 w-3.5 shrink-0 text-[#f0a35c]" />, label: "have.partly" },
  no: { icon: <X className="h-3.5 w-3.5 shrink-0 text-[#ef8f72]" />, label: "have.no" },
  unknown: { icon: <span className="block h-1 w-1 rounded-full bg-[#a5928c]" />, label: "have.unknown" },
};

function GuideCard({ guide, title }: { guide: GuideSlot; title: string }) {
  const { t, ts } = useI18n();
  const { locName, locStat } = useLocalizedGameTexts(
    [guide.unique, guide.base].filter((name): name is string => Boolean(name)),
    guide.wants.map((want) => want.text)
  );
  return (
    <Card title={title}>
      {guide.from_level !== null && <div className="mb-1 text-[#f0a35c]">{t("advice.from_level", { n: guide.from_level })}</div>}
      {guide.unique && (
        <div className="font-medium text-[#f29f4b]">
          {locName(guide.unique)}
          {guide.wearing_unique && <span className="font-normal text-[#86d996]"> ({ts("Equipped")})</span>}
        </div>
      )}
      {guide.base && <div className="font-medium">{locName(guide.base)}</div>}
      {guide.wants.length > 0 && (
        <ul className="mt-1 space-y-0.5">
          {guide.wants.map((want, i) => (
            <li key={i} className="flex items-start gap-2" title={t(HAVE[want.have].label)}>
              <span className="flex h-[21px] w-3.5 shrink-0 items-center justify-center" aria-label={t(HAVE[want.have].label)}>
                {HAVE[want.have].icon}
              </span>
              {locStat(want.text)}
            </li>
          ))}
        </ul>
      )}
      {guide.notes.length > 0 && (
        <div className="mt-2 space-y-1 text-xs text-[#a5928c]">
          {guide.notes.map((note, i) => (
            <p key={i}>{note}</p>
          ))}
        </div>
      )}
    </Card>
  );
}

interface ItemAdvicePopoverProps {
  item: MobalyticsItem;
  rating?: ItemRating;
  box: DOMRect;
  board?: DOMRect;
  sessionId: string | null;
  guide?: GuideSlot;
  swapGuide?: GuideSlot;
  /** A weapon of a set PoB2 is not calculating with */
  inactiveSet?: boolean;
  onAsk: () => void;
  onClose: () => void;
}

/** Opens beside a clicked item. Advice is only looked up, and shown, when the player asks for it. */
export default function ItemAdvicePopover(props: ItemAdvicePopoverProps) {
  const { item, rating, box, board, sessionId, guide, swapGuide, inactiveSet, onClose } = props;
  const { t, ts } = useI18n();
  const { locName } = useLocalizedGameTexts([item.name], []);
  const ref = useRef<HTMLDivElement | null>(null);
  const [top, setTop] = useState(box.top);
  const [asked, setAsked] = useState(false);
  const [upgrade, setUpgrade] = useState<ItemUpgrade | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  // Direct deterministic PoB2 Trader lookup (0 LLM tokens!)
  const [liveBusy, setLiveBusy] = useState(false);
  const [liveResult, setLiveResult] = useState<FindBestLiveResult | null>(null);
  const [queryFallback, setQueryFallback] = useState<PobTradeQueryResult | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [weights, setWeights] = useState(WEIGHT_PRESETS[0].id);
  const [budgetAmount, setBudgetAmount] = useState("22");
  const [budgetCurrency, setBudgetCurrency] = useState("divine");

  useEffect(() => {
    const saved = readSavedBudget();
    if (saved.amount.trim()) {
      setBudgetAmount(saved.amount.trim());
      setBudgetCurrency(saved.currency);
    }
  }, []);

  const calculated = CALCULATED_SLOTS.has(item.slot);

  useLayoutEffect(() => {
    const fit = () => {
      const height = ref.current?.offsetHeight ?? 0;
      setTop(Math.max(CARD_MARGIN, Math.min(box.top, window.innerHeight - height - CARD_MARGIN)));
    };
    fit();
    const observer = new ResizeObserver(fit);
    if (ref.current) observer.observe(ref.current);
    return () => observer.disconnect();
  }, [box]);

  useEffect(() => {
    const onPointerDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", onClose);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onClose);
    };
  }, [onClose]);

  const suggest = async () => {
    setAsked(true);
    setError(null);
    if (!calculated || inactiveSet || !sessionId) return;
    try {
      setUpgrade(await findItemUpgrade(sessionId, item.slot));
    } catch (err) {
      setError(errorText("err.advice", err));
    }
  };

  const runDirectPoBTrader = async (opts?: { includeWhispers?: boolean; relaxFactor?: number }) => {
    if (!calculated || inactiveSet || !sessionId || liveBusy) return;
    setLiveBusy(true);
    setLiveError(null);
    setLiveResult(null);
    setQueryFallback(null);
    const total = Number(budgetAmount);
    if (!Number.isFinite(total) || total <= 0) {
      // Used to silently search with 22 instead of what the player typed.
      setLiveError("Enter a total budget above 0 first.");
      return;
    }
    const validTotal = total;
    const perSlotCap = Math.round(validTotal * 0.4 * 100) / 100;
    const instantOnly = !opts?.includeWhispers;
    const relaxFactor = opts?.relaxFactor ?? 1.0;
    try {
      const res = await findBestLiveUpgrade(sessionId, {
        slot: item.slot,
        total_budget: validTotal,
        currency: budgetCurrency,
        weights,
        instant_buyout_only: instantOnly,
        weight_relax_factor: relaxFactor,
      });
      if (res.error === "price_check_disabled") {
        // Live price check is OFF — fall back to headless PoB2 weighted URL (0 GGG API calls, 0 LLM tokens).
        const q = await generatePobTradeQuery(sessionId, {
          slot: item.slot,
          weights,
          max_price: perSlotCap,
          currency: budgetCurrency,
        });
        setLiveResult(res);
        setQueryFallback(q);
        if (!q.ok || !q.url) {
          // Neither result card renders in this case: say why instead of showing nothing.
          setLiveError(
            `Live price check is off, and PoB2 could not build the weighted query${q.error ? ` (${q.error})` : ""}.`
          );
        }
      } else {
        setLiveResult(res);
      }
    } catch (err) {
      setLiveError(err instanceof Error ? err.message : "Could not query PoB2 trade finder.");
    } finally {
      setLiveBusy(false);
    }
  };

  const appliedConstraints = liveResult?.applied_constraints?.length
    ? liveResult.applied_constraints
    : queryFallback?.applied_constraints || [];

  return (
    <div
      ref={ref}
      role="dialog"
      aria-label={t("advice.label", { name: locName(item.name) })}
      className="fixed z-[60] space-y-2.5 overflow-y-auto rounded-lg border border-[#3a2a1a] bg-[#0a0708] p-3.5 text-[13px] leading-[1.55] text-[#ddd2c6] shadow-[0_18px_48px_rgba(0,0,0,0.82)]"
      style={{
        left: cardLeft(box, board),
        top,
        width: CARD_WIDTH,
        maxWidth: `calc(100vw - ${2 * CARD_MARGIN}px)`,
        maxHeight: `calc(100vh - ${2 * CARD_MARGIN}px)`,
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className={`font-semibold ${item.is_unique ? "text-[#f29f4b]" : "text-[#f2de9b]"}`}>{locName(item.name)}</div>
          <div className="text-xs text-[#a5928c]">{ts(item.slot_label)}</div>
        </div>
        <button type="button" onClick={onClose} aria-label={t("settings.close")} className="rounded p-0.5 text-[#a5928c] hover:text-white">
          <X className="h-4 w-4" />
        </button>
      </div>

      {rating && <RatingBreakdownCard rating={rating} />}

      {calculated && !inactiveSet && sessionId && (
        <div className="space-y-1.5 rounded-lg border border-[#33211b] bg-[#110a0b] p-2.5 text-[11px]">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-[#dfba78]">Direct PoB2 Trader (0 AI tokens)</span>
            <select
              value={weights}
              onChange={(e) => setWeights(e.target.value)}
              className="rounded border border-[#3a1e20] bg-[#0b0607] px-1.5 py-0.5 text-[10px] text-[#e8dcd5]"
            >
              {WEIGHT_PRESETS.map((p) => (
                <option key={p.id} value={p.id}>{p.label}</option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-1.5">
            <input
              type="number"
              min="0.1"
              step="any"
              value={budgetAmount}
              onChange={(e) => setBudgetAmount(e.target.value)}
              aria-label="Total budget"
              className="w-16 rounded border border-[#3a1e20] bg-[#0b0607] px-1.5 py-0.5 text-[#f3e9dc]"
            />
            <select
              value={budgetCurrency}
              onChange={(e) => setBudgetCurrency(e.target.value)}
              aria-label="Budget currency"
              className="rounded border border-[#3a1e20] bg-[#0b0607] px-1.5 py-0.5 text-[#e8dcd5]"
            >
              <option value="divine">Div</option>
              <option value="exalted">Ex</option>
              <option value="chaos">Chaos</option>
            </select>
            <button
              type="button"
              onClick={() => void runDirectPoBTrader()}
              disabled={liveBusy}
              className="ml-auto inline-flex items-center gap-1 rounded border border-[#b58a42] bg-[#24170c] px-2.5 py-1 font-semibold text-[#f2d291] hover:border-[#ebd094] disabled:opacity-50"
            >
              {liveBusy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Search className="h-3 w-3" />}
              {liveBusy ? "Checking…" : "Find best live item"}
            </button>
          </div>
        </div>
      )}

      {liveError && <p className="text-xs text-[#f0a35c]">{liveError}</p>}

      {appliedConstraints.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {appliedConstraints.map((c) => (
            <span
              key={c}
              className="inline-flex items-center gap-1 rounded border border-emerald-800/70 bg-emerald-950/40 px-1.5 py-0.5 text-[10px] text-emerald-300"
            >
              <ShieldCheck className="h-2.5 w-2.5 shrink-0" />
              {c}
            </span>
          ))}
        </div>
      )}

      {liveResult && liveResult.error === "price_check_disabled" && queryFallback?.ok && queryFallback.url && (
        <Card title="PoB2 weighted search ready" tone="border-[#6b5230]">
          <p className="mb-2 text-[11px] text-[#c3b092]">
            Live price check is off in Settings, so listings weren&apos;t fetched — open this exact PoB2 Trader query (capped at {queryFallback.max_price} {queryFallback.currency}, auto Spirit/Res protected).
          </p>
          <a
            href={queryFallback.url}
            onClick={(e) => void openTradeLink(e, queryFallback.url)}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded border border-[#b58a42] bg-[#24170c] px-2.5 py-1 text-xs font-semibold text-[#f2d291] hover:border-[#ebd094]"
          >
            Open PoB2 Trade Query
            <ExternalLink className="h-3 w-3" />
          </a>
        </Card>
      )}

      {liveResult && liveResult.error && liveResult.error !== "price_check_disabled" && (
        <div className="space-y-1.5 rounded border border-amber-700/60 bg-amber-950/30 p-2 text-[11px] text-amber-200">
          <p>{liveResult.message || liveResult.error}</p>
          {liveResult.weighted_trade_url && (
            <a
              href={liveResult.weighted_trade_url}
              onClick={(e) => void openTradeLink(e, liveResult.weighted_trade_url ?? undefined)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-medium text-[#f2d291] underline"
            >
              Open weighted search (needs trade site login)
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
        </div>
      )}

      {liveResult && !liveResult.error && (
        <div className="space-y-2">
          {liveResult.winner ? (
            <>
              <div className="text-[11px] font-semibold text-[#86d996]">
                #1 Best Match ({liveResult.evaluated_count} compared · cap {liveResult.budget_plan?.per_slot_cap} {liveResult.budget_plan?.currency})
              </div>
              {liveResult.partial && (
                <p className="text-[10px] text-amber-300">
                  Partial results: the trade rate limit stopped the lookup early, so not every listing was compared.
                </p>
              )}
              <LiveItemRow item={liveResult.winner} primary />
              {liveResult.runner_ups && liveResult.runner_ups.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-[#9c8985]">Runner-ups</div>
                  {liveResult.runner_ups.map((ru, i) => (
                    <LiveItemRow key={`${ru.name}-${i}`} item={ru} />
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="space-y-1.5">
              <p className="text-[11px] text-[#c3b092]">{liveResult.message || "No matching listings found."}</p>
              {liveResult.runner_ups?.map((ru, i) => <LiveItemRow key={`${ru.name}-${i}`} item={ru} />)}
              {liveResult.retry_options && liveResult.retry_options.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {liveResult.retry_options.map((opt) => (
                    <button
                      key={opt.action}
                      type="button"
                      disabled={liveBusy}
                      title={opt.description}
                      onClick={() =>
                        void runDirectPoBTrader(
                          opt.action === "include_whispers"
                            ? { includeWhispers: true, relaxFactor: liveResult.weight_relax_factor ?? 1.0 }
                            : { includeWhispers: liveResult.instant_buyout_only === false, relaxFactor: opt.factor ?? 0.9 }
                        )
                      }
                      className="rounded border border-[#6b5230] bg-[#1a120a] px-2 py-0.5 text-[10px] font-medium text-[#f2d291] hover:border-[#ebd094] disabled:opacity-50"
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {liveResult.weighted_trade_url && (
            <a
              href={liveResult.weighted_trade_url}
              onClick={(e) => void openTradeLink(e, liveResult.weighted_trade_url ?? undefined)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-[11px] text-[#dfba78] hover:underline"
            >
              Open full weighted PoB2 search (needs trade site login)
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {!asked && (
          <button
            type="button"
            onClick={() => void suggest()}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#6b5230] bg-[#18110a] px-2.5 py-1 text-xs font-medium text-[#ecc987] transition hover:border-[#dfba78]"
          >
            <Sparkles className="h-3.5 w-3.5" /> {t("advice.suggest")}
          </button>
        )}
        <button
          type="button"
          onClick={props.onAsk}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#3a2224] px-2.5 py-1 text-xs text-[#c9bcb0] transition hover:border-[#6b5230]"
        >
          <MessageSquare className="h-3.5 w-3.5" /> {t("advice.add_chat")}
        </button>
      </div>

      {asked && (
        <>
          {error ? (
            <p className="text-[#f0a35c]">{error}</p>
          ) : !calculated ? (
            <p className="text-[#a5928c]">{t("advice.flask")}</p>
          ) : inactiveSet ? (
            <p className="text-[#a5928c]">
              {t("advice.inactive_set", { sync: t("nav.sync_pob") })}
            </p>
          ) : upgrade === undefined ? (
            <p className="flex items-center gap-2 text-[#a5928c]">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> {t("advice.trying")}
            </p>
          ) : upgrade ? (
            <ReplaceCard upgrade={upgrade} />
          ) : (
            <p className="text-[#a5928c]">{t("advice.none")}</p>
          )}
          {guide && <GuideCard guide={guide} title={t("advice.guide")} />}
          {swapGuide && <GuideCard guide={swapGuide} title={t("advice.guide_set2")} />}
        </>
      )}
    </div>
  );
}
