"use client";

import { useState } from "react";
import { Coins, Sparkles } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { CURRENCIES, budgetLabel, upgradeRequest, useUpgradeBudget } from "@/lib/upgradeBudget";

const FIELD = "rounded border border-[#3a1e20] bg-[#0b0607] px-2 py-0.5 text-[#e8dcd5] placeholder-[#6f5d57]";

/** "Suggest upgrades" and the budget it asks with: two buttons of the chat toolbar and a row that opens below it. */
export default function UpgradeTools({ disabled, onAsk }: { disabled: boolean; onAsk: (question: string) => void }) {
  const { t } = useI18n();
  const [budget, setBudget] = useUpgradeBudget();
  const [open, setOpen] = useState(false);
  const label = budgetLabel(budget);

  return (
    <>
      <button
        type="button"
        disabled={disabled}
        onClick={() => onAsk(upgradeRequest(budget))}
        title={t("toolbar.suggest_upgrades_tip")}
        className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-[#b58a42] bg-[#24170c] px-2.5 py-1 text-[11px] font-semibold text-[#f2d291] transition hover:border-[#ebd094] disabled:opacity-40"
      >
        <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#dfba78]" />
        {label ? t("toolbar.suggest_upgrades_budget", { budget: label }) : t("toolbar.suggest_upgrades")}
      </button>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        title={t("toolbar.budget_tip")}
        className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border border-[#3f2023] bg-[#140b0c] px-2 py-1 text-[11px] text-[#c7b5ae] transition hover:border-[#dfba78]"
      >
        <Coins className="h-3 w-3 shrink-0 text-[#dfba78]" />
        {label || t("toolbar.budget")}
      </button>
      {open && (
        <div className="order-last flex basis-full flex-wrap items-center gap-2 rounded-lg border border-[#3a1e20] bg-[#12090b] px-2.5 py-1.5 text-[11px]">
          <span className="text-[#a89690]">{t("toolbar.budget_title")}</span>
          <input
            type="number"
            min="0"
            step="any"
            value={budget.amount}
            onChange={(e) => setBudget({ ...budget, amount: e.target.value })}
            placeholder={t("toolbar.budget_no_cap")}
            aria-label={t("toolbar.budget_title")}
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
                {c.name}
              </option>
            ))}
          </select>
          {budget.amount && (
            <button type="button" onClick={() => setBudget({ ...budget, amount: "" })} className="text-[#9c8985] hover:text-[#dfba78]">
              {t("toolbar.budget_clear")}
            </button>
          )}
          <button type="button" onClick={() => setOpen(false)} className="ml-auto text-[#dfba78] hover:underline">
            {t("toolbar.budget_done")}
          </button>
        </div>
      )}
    </>
  );
}
