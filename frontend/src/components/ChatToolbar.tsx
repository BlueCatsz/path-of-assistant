"use client";

import { ReactNode, useEffect, useState } from "react";
import {
  ClipboardPaste,
  Coins,
  Search,
  Sparkles,
  Undo2,
  Waypoints,
} from "lucide-react";
import { useI18n } from "@/lib/i18n";

const BUDGET_STORAGE_KEY = "poa_upgrade_budget";

interface ChatToolbarProps {
  hasBuild: boolean;
  localChanges: number;
  undoing: boolean;
  isStreaming?: boolean;
  onCompareItem: () => void;
  onUndo: () => void;
  /** Start a question in the input box for the player to finish. */
  onPrefill: (text: string) => void;
  /** Send a compact, token-efficient build upgrade request with optional currency budget. */
  onSuggestUpgrades?: (budget: { amount: string; currency: string }) => void;
  /** Ask the AI for exact PoB2 passive respec / next-points advice with Red/Green tree diff. */
  onRespec?: () => void;
  /** Shown at the end of the row */
  children?: ReactNode;
}

/** Item and build questions, one click away from the chat input. */
export default function ChatToolbar(props: ChatToolbarProps) {
  const { t } = useI18n();
  const [budgetOpen, setBudgetOpen] = useState(false);
  const [budgetAmount, setBudgetAmount] = useState("");
  const [budgetCurrency, setBudgetCurrency] = useState("exalted");

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(BUDGET_STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (typeof parsed?.amount === "string") setBudgetAmount(parsed.amount);
        if (typeof parsed?.currency === "string") setBudgetCurrency(parsed.currency);
      }
    } catch {
      // ignore storage errors
    }
  }, []);

  const saveBudget = (amount: string, currency: string) => {
    setBudgetAmount(amount);
    setBudgetCurrency(currency);
    try {
      window.localStorage.setItem(BUDGET_STORAGE_KEY, JSON.stringify({ amount, currency }));
    } catch {
      // ignore storage errors
    }
  };

  const icon = "h-3.5 w-3.5 shrink-0 text-[#dfba78]";
  const tool = (label: string, title: string, glyph: ReactNode, onClick: () => void, disabled = false) => (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-[#3f2023] bg-[#140b0c] px-2.5 py-1 text-[11px] font-medium text-[#e6dfd7] transition hover:border-[#dfba78] disabled:opacity-40"
    >
      {glyph}
      {label}
    </button>
  );
  const budgetNumber = Number(budgetAmount.trim());
  const budgetValid = budgetAmount.trim() !== "" && Number.isFinite(budgetNumber) && budgetNumber > 0;
  const budgetLabel = budgetValid
    ? `${budgetAmount.trim()} ${budgetCurrency === "divine" ? "Div" : budgetCurrency === "chaos" ? "Chaos" : "Ex"}`
    : "";
  return (
    <div className="mb-2 space-y-1.5">
      <div className="flex flex-wrap items-center gap-1.5" role="toolbar" aria-label={t("toolbar.label")}>
        {props.hasBuild && props.onSuggestUpgrades && (
          <>
            <button
              type="button"
              disabled={props.isStreaming}
              onClick={() => props.onSuggestUpgrades?.({ amount: budgetValid ? budgetAmount.trim() : "", currency: budgetCurrency })}
              title={t("toolbar.suggest_upgrades_tip")}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-[#b58a42] bg-[#24170c] px-2.5 py-1 text-[11px] font-semibold text-[#f2d291] transition hover:border-[#ebd094] disabled:opacity-40"
            >
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#dfba78]" />
              {budgetLabel ? t("toolbar.suggest_upgrades_budget", { budget: budgetLabel }) : t("toolbar.suggest_upgrades")}
            </button>
            <button
              type="button"
              onClick={() => setBudgetOpen((v) => !v)}
              title={t("toolbar.budget_tip")}
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border border-[#3f2023] bg-[#140b0c] px-2 py-1 text-[11px] text-[#c7b5ae] transition hover:border-[#dfba78]"
            >
              <Coins className="h-3 w-3 shrink-0 text-[#dfba78]" />
              {budgetLabel ? budgetLabel : t("toolbar.budget")}
            </button>
          </>
        )}
        {tool(
          t("toolbar.compare"),
          props.hasBuild ? t("toolbar.compare_tip_build") : t("toolbar.compare_tip_nobuild"),
          <ClipboardPaste className={icon} />,
          props.onCompareItem
        )}
        {tool(
          t("toolbar.price"),
          t("toolbar.price_tip"),
          <Coins className={icon} />,
          () => props.onPrefill(t("toolbar.price_prefill"))
        )}
        {tool(
          t("toolbar.trade"),
          t("toolbar.trade_tip"),
          <Search className={icon} />,
          () => props.onPrefill(t("toolbar.trade_prefill"))
        )}
        {props.hasBuild && props.onRespec &&
          tool(
            t("toolbar.respec"),
            t("toolbar.respec_tip"),
            <Waypoints className={icon} />,
            props.onRespec,
            props.isStreaming
          )}
        {tool(
          t("toolbar.passive_path"),
          t("toolbar.passive_path_tip"),
          <Waypoints className={icon} />,
          () => props.onPrefill(t("toolbar.passive_path_prefill"))
        )}
        {props.localChanges > 0 &&
          tool(
            t("toolbar.undo_equipped", { count: props.localChanges }),
            t("toolbar.undo_tip"),
            <Undo2 className={icon} />,
            props.onUndo,
            props.undoing
          )}
        {props.children}
      </div>
      {budgetOpen && props.hasBuild && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-[#3a1e20] bg-[#12090b] px-2.5 py-1.5 text-[11px]">
          <span className="text-[#a89690]">{t("toolbar.budget_title")}</span>
          <input
            type="number"
            min="0"
            step="any"
            value={budgetAmount}
            onChange={(e) => saveBudget(e.target.value, budgetCurrency)}
            placeholder={t("toolbar.budget_no_cap")}
            className="w-20 rounded border border-[#3a1e20] bg-[#0b0607] px-2 py-0.5 text-[#f3e9dc] placeholder-[#6f5d57]"
          />
          <select
            value={budgetCurrency}
            onChange={(e) => saveBudget(budgetAmount, e.target.value)}
            className="rounded border border-[#3a1e20] bg-[#0b0607] px-2 py-0.5 text-[#e8dcd5]"
          >
            <option value="exalted">Exalted</option>
            <option value="divine">Divine</option>
            <option value="chaos">Chaos</option>
          </select>
          {budgetAmount && (
            <button
              type="button"
              onClick={() => saveBudget("", budgetCurrency)}
              className="text-[#9c8985] hover:text-[#dfba78]"
            >
              {t("toolbar.budget_clear")}
            </button>
          )}
          <button
            type="button"
            onClick={() => setBudgetOpen(false)}
            className="ml-auto text-[#dfba78] hover:underline"
          >
            {t("toolbar.budget_done")}
          </button>
        </div>
      )}
    </div>
  );
}
