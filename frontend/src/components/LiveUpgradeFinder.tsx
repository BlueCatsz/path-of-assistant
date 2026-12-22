"use client";

import { type ReactNode, useState } from "react";
import { AlertTriangle, Check, Copy, ExternalLink, Loader2, Search, ShieldCheck } from "lucide-react";
import {
  type FindBestLiveItem,
  type FindBestLiveResult,
  type FindBestRetryOption,
  type PobTradeQueryResult,
  findBestLiveUpgrade,
  generatePobTradeQuery,
  openTradeLink,
} from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import { errorText } from "@/lib/translate";
import { CURRENCIES, budgetTotal, perItemCap, useUpgradeBudget } from "@/lib/upgradeBudget";
import { tone, useNumbers } from "./PassiveRespecPanel";

/** What PoB2 weighs the mods by */
const GOALS = [
  { weights: "TotalDPS:1.0,TotalEHP:0.5", label: "DPS + EHP" },
  { weights: "TotalDPS:1.0", label: "DPS" },
  { weights: "TotalEHP:1.0,TotalDPS:0.3", label: "EHP" },
];
const SHOWN_MODS = 6;

const FIELD = "rounded border border-[#3a1e20] bg-[#0b0607] px-1.5 py-0.5 text-[#e8dcd5]";
const GOLD_BUTTON =
  "inline-flex items-center gap-1 rounded border border-[#b58a42] bg-[#24170c] px-2 py-0.5 font-semibold text-[#f2d291] hover:border-[#ebd094] disabled:opacity-50";

function TradeLink({ url, className = GOLD_BUTTON, children }: { url: string; className?: string; children: ReactNode }) {
  return (
    <a href={url} onClick={(e) => void openTradeLink(e, url)} target="_blank" rel="noopener noreferrer" className={className}>
      {children}
      <ExternalLink className="h-3 w-3 shrink-0" />
    </a>
  );
}

function Warning({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-1 text-amber-200">
      <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
      <span>{children}</span>
    </div>
  );
}

function WhisperButton({ whisper }: { whisper: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!(await copyText(whisper))) return;
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <button
      type="button"
      onClick={() => void copy()}
      className="inline-flex items-center gap-1 rounded border border-[#3a2224] px-2 py-0.5 text-[#c9bcb0] hover:border-[#b58a42]"
    >
      {copied ? <Check className="h-2.5 w-2.5 text-emerald-400" /> : <Copy className="h-2.5 w-2.5" />}
      {t(copied ? "common.copied" : "live.whisper")}
    </button>
  );
}

/** One listing: its price, what PoB2 calculates with it, and what it would break. */
function Listing({ item, best = false }: { item: FindBestLiveItem; best?: boolean }) {
  const { t, ts } = useI18n();
  const { number, percent } = useNumbers();
  const mods = best ? (item.mods ?? []).slice(0, SHOWN_MODS) : [];
  const { locStat } = useLocalizedGameTexts([], mods);
  const breaks = [...item.res_cap_breaks, ...(item.spirit_breaks ?? []), ...(item.attr_breaks ?? [])];
  const inBudgetCurrency = item.price_in_budget_currency;

  const change = (name: string, before: number, after: number, pct = 0) => (
    <span>
      {name}{" "}
      <strong className={tone(after - before)}>
        {after > before ? "+" : ""}
        {number(after - before)} ({percent(pct)})
      </strong>
    </span>
  );

  return (
    <div className={`space-y-1 rounded border p-2 ${best ? "border-[#3f6b47] bg-[#101812]" : "border-[#2f201b] bg-[#120c0b]"}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 font-semibold text-[#f3e4b2]">
          {item.name}
          {item.best_value && <span className="ml-1.5 text-[10px] font-medium text-[#86d996]">{t("live.best_value")}</span>}
        </div>
        <span className="shrink-0 rounded bg-[#24170c] px-1.5 py-0.5 font-mono text-[10px] text-[#f2d291]">
          {item.price_amount} {item.price_currency}
          {inBudgetCurrency != null && ` (≈ ${number(inBudgetCurrency, 2)})`}
        </span>
      </div>
      <div className="flex flex-wrap gap-x-2.5 tabular-nums text-[#cfc2b7]">
        {change("DPS", item.dps_before, item.dps_after, item.dps_pct)}
        {change("EHP", item.ehp_before, item.ehp_after, item.ehp_pct)}
      </div>
      {mods.length > 0 && (
        <ul className="border-t border-[#263829] pt-1 text-[10px] text-[#a7c4d9]">
          {mods.map((mod, i) => (
            <li key={i}>{locStat(mod)}</li>
          ))}
        </ul>
      )}
      <div className="text-[10px]">
        {item.marginal_warning && <Warning>{ts(item.marginal_warning)}</Warning>}
        {breaks.map((text) => (
          <Warning key={text}>{ts(text)}</Warning>
        ))}
        {breaks.length === 0 && (
          <div className="flex items-start gap-1 text-emerald-400">
            <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0" />
            {t("live.safe")}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
        <TradeLink url={item.direct_trade_url}>{t("live.open")}</TradeLink>
        {item.whisper && <WhisperButton whisper={item.whisper} />}
      </div>
    </div>
  );
}

const RETRY = {
  include_whispers: { label: "live.retry_whispers", tip: "live.retry_whispers_tip" },
  relax_weights: { label: "live.retry_lower", tip: "live.retry_lower_tip" },
} as const;

function Listings({ result, busy, onRetry }: { result: FindBestLiveResult; busy: boolean; onRetry: (option: FindBestRetryOption) => void }) {
  const { t, ts } = useI18n();
  const { winner, budget_plan: plan } = result;
  const others = (result.runner_ups ?? []).map((item, i) => <Listing key={`${item.name}-${i}`} item={item} />);
  return (
    <>
      {winner && (
        <div className="font-semibold text-[#86d996]">
          {t("live.best", { n: result.evaluated_count ?? "", cap: plan?.per_slot_cap ?? "", currency: plan?.currency ?? "" })}
        </div>
      )}
      {result.message && <p className="text-[#c3b092]">{ts(result.message)}</p>}
      {result.partial && <Warning>{t("live.partial")}</Warning>}
      {winner && <Listing item={winner} best />}
      {winner && others.length > 0 && <div className="font-semibold text-[#9c8985]">{t("live.others")}</div>}
      {others}
      {(result.retry_options ?? []).map((option) => (
        <button
          key={option.action}
          type="button"
          disabled={busy}
          title={t(RETRY[option.action].tip)}
          onClick={() => onRetry(option)}
          className={`mr-1.5 ${GOLD_BUTTON}`}
        >
          {t(RETRY[option.action].label)}
        </button>
      ))}
    </>
  );
}

/** What was searched for: the live lookup, or only PoB2's search link while the live price check is off. */
type Answer = { live: FindBestLiveResult; link?: undefined } | { live?: undefined; link: PobTradeQueryResult };

/** Listings on the trade site that PoB2 calls an upgrade for one slot, found without the AI. */
export default function LiveUpgradeFinder({ sessionId, slot }: { sessionId: string; slot: string }) {
  const { t, ts } = useI18n();
  const [budget, setBudget] = useUpgradeBudget();
  const [weights, setWeights] = useState(GOALS[0].weights);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState("");

  const search = async (options: { instant_buyout_only?: boolean; weight_relax_factor?: number } = {}) => {
    setAnswer(null);
    const total = budgetTotal(budget);
    if (total === null) {
      setError(t("live.need_budget"));
      return;
    }
    setError("");
    setBusy(true);
    try {
      const { currency } = budget;
      const live = await findBestLiveUpgrade(sessionId, { slot, weights, total_budget: total, currency, ...options });
      if (live.error === "price_check_disabled") {
        setAnswer({ link: await generatePobTradeQuery(sessionId, { slot, weights, max_price: perItemCap(total), currency }) });
      } else {
        setAnswer({ live });
      }
    } catch (err) {
      setError(errorText("err.live", err));
    } finally {
      setBusy(false);
    }
  };

  // Asks for what the last search asked for, changed in one point
  const retry = ({ action, factor }: FindBestRetryOption) => {
    const last = answer?.live;
    void search({
      instant_buyout_only: action === "include_whispers" ? false : last?.instant_buyout_only,
      weight_relax_factor: action === "relax_weights" ? factor : last?.weight_relax_factor,
    });
  };

  const { live, link } = answer ?? {};
  const kept = (live ?? link)?.applied_constraints ?? [];
  const { locStat } = useLocalizedGameTexts([], kept.map((text) => text.replace(/^Keep /, "")));
  const failure = live?.error ? live.message ?? live.error : link && !link.ok ? link.message ?? link.error : "";
  const searchLink = live?.weighted_trade_url ?? link?.url;

  return (
    <section className="space-y-2 rounded-lg border border-[#33211b] bg-[#110a0b] p-2.5 text-[11px]">
      <h3 className="font-semibold text-[#dfba78]">{t("live.title")}</h3>
      <div className="flex flex-wrap items-center gap-1.5">
        <select value={weights} onChange={(e) => setWeights(e.target.value)} aria-label={t("respec.goal")} className={FIELD}>
          {GOALS.map((goal) => (
            <option key={goal.weights} value={goal.weights}>
              {goal.label}
            </option>
          ))}
        </select>
        <input
          type="number"
          min="0"
          step="any"
          value={budget.amount}
          onChange={(e) => setBudget({ ...budget, amount: e.target.value })}
          placeholder={t("toolbar.budget")}
          aria-label={t("toolbar.budget")}
          title={t("toolbar.budget_tip")}
          className={`w-20 ${FIELD}`}
        />
        <select
          value={budget.currency}
          onChange={(e) => setBudget({ ...budget, currency: e.target.value })}
          aria-label={t("toolbar.budget_title")}
          className={FIELD}
        >
          {CURRENCIES.map((c) => (
            <option key={c.id} value={c.id}>
              {c.short}
            </option>
          ))}
        </select>
        <button type="button" onClick={() => void search()} disabled={busy} className={GOLD_BUTTON}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Search className="h-3 w-3" />}
          {t("live.run")}
        </button>
      </div>

      {error && <Warning>{error}</Warning>}
      {kept.length > 0 && (
        <ul className="text-[10px] text-emerald-300">
          {kept.map((text) => (
            <li key={text} className="flex items-start gap-1">
              <ShieldCheck className="mt-0.5 h-3 w-3 shrink-0" />
              {ts(text, locStat)}
            </li>
          ))}
        </ul>
      )}
      {link?.ok && <p className="text-[#c3b092]">{t("live.off", { cap: link.max_price ?? "", currency: link.currency ?? "" })}</p>}
      {failure ? <Warning>{ts(failure)}</Warning> : live && <Listings result={live} busy={busy} onRetry={retry} />}
      {searchLink && (
        <div>
          <TradeLink url={searchLink} className="inline-flex items-center gap-1 text-[#dfba78] hover:underline">
            {t("live.open_search")}
          </TradeLink>
        </div>
      )}
    </section>
  );
}
