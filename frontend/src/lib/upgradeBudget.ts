import { useSyncExternalStore } from "react";

/** What the player wants to spend on upgrades. One saved value for the chat toolbar and the item window. */
export interface UpgradeBudget {
  /** As typed: may be empty or not a number */
  amount: string;
  currency: string;
}

/** Currencies the trade site searches prices in; the names are the same in every language. */
export const CURRENCIES = [
  { id: "exalted", name: "Exalted", short: "Ex" },
  { id: "divine", name: "Divine", short: "Div" },
  { id: "chaos", name: "Chaos", short: "Chaos" },
];

const STORAGE_KEY = "poa_upgrade_budget";
const NO_BUDGET: UpgradeBudget = { amount: "", currency: "exalted" };
/** Share of the budget for one item, so it reaches for two or three slots. Same as DEFAULT_PER_SLOT_SHARE of the server. */
const PER_SLOT_SHARE = 0.4;

const listeners = new Set<() => void>();
let current: UpgradeBudget | null = null;

function readSaved(): UpgradeBudget {
  try {
    const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? "null");
    if (typeof saved?.amount === "string" && CURRENCIES.some((c) => c.id === saved.currency)) {
      return { amount: saved.amount, currency: saved.currency };
    }
  } catch {
    // Without storage, or with something else in it, there is no budget
  }
  return NO_BUDGET;
}

function saveBudget(budget: UpgradeBudget): void {
  current = budget;
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(budget));
  } catch {
    // Kept until the page is closed
  }
  listeners.forEach((changed) => changed());
}

function subscribe(changed: () => void): () => void {
  listeners.add(changed);
  return () => listeners.delete(changed);
}

export function useUpgradeBudget(): [UpgradeBudget, (budget: UpgradeBudget) => void] {
  return [useSyncExternalStore(subscribe, () => (current ??= readSaved()), () => NO_BUDGET), saveBudget];
}

/** The budget as a number, null when it is not one above 0. */
export function budgetTotal({ amount }: UpgradeBudget): number | null {
  const total = Number(amount.trim());
  return Number.isFinite(total) && total > 0 ? total : null;
}

/** The most one item may cost. */
export function perItemCap(total: number): number {
  return Math.max(0.01, Math.round(total * PER_SLOT_SHARE * 100) / 100);
}

/** "22 Div", "" without a budget. */
export function budgetLabel(budget: UpgradeBudget): string {
  const total = budgetTotal(budget);
  return total === null ? "" : `${total} ${CURRENCIES.find((c) => c.id === budget.currency)?.short ?? budget.currency}`;
}

/** The request behind "Suggest upgrades": names the tools, so the AI needs two or three calls instead of a search. */
export function upgradeRequest(budget: UpgradeBudget): string {
  const { currency } = budget;
  const total = budgetTotal(budget);
  const cap = total === null ? null : perItemCap(total);
  const steps =
    total === null
      ? "Total budget: not set. Call `pob-upgrades --id <id> --limit 3` ONCE, then call `pob-trade-query` for the top 1-2 slots (automatic Spirit/Res protection is ON)."
      : `Total budget: ${total} ${currency} (~${cap} ${currency}/slot cap so you don't splurge on 1 item). Step 1: call \`pob-upgrades --id <id> --limit 3\` ONCE. Step 2: pick the top 1-2 weakest slots (prioritizing guide drift / Spirit / Res issues) and call \`pob-find-best --id <id> --total-budget ${total} --currency ${currency} --slot "<slot>" --weights "..."\` (automatic Spirit/Res floor protection is ON; add \`--require-stat\` only if needed). If Live price check is OFF, call \`pob-trade-query --id <id> --slot "<slot>" --weights "..." --max-price ${cap} --currency ${currency}\` instead.`;
  return `Suggest the highest-impact upgrades using context already loaded. ${steps} Keep tool calls tight (2-3 max — do NOT call read_file or passive searches unless needed). Reply with a concise ranked plan + direct buy links + 1-line Spirit/Res fix.`;
}
