// Choices saved by the backend (backend/data/app_settings.json), so they survive restarts and
// are seen by the CLI tool and the MCP server too.

const API_BASE = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "";

export interface PriceCheckSetting {
  enabled: boolean;
  /** Where the current value comes from. "environment" cannot be changed from the app. */
  source: "environment" | "settings" | "env_file" | "default";
  locked: boolean;
  risk_note: string;
}

export interface AppSettings {
  trade_price_check: PriceCheckSetting;
  open_in_app_window: boolean;
}

async function readError(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    return typeof body?.detail === "string" ? body.detail : fallback;
  } catch {
    return fallback;
  }
}

export async function getAppSettings(): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/api/settings`);
  if (!res.ok) throw new Error(await readError(res, "Could not load settings."));
  return res.json();
}

export async function setPriceCheckEnabled(enabled: boolean): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/api/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ trade_price_check_enabled: enabled }),
  });
  if (!res.ok) throw new Error(await readError(res, "Could not save the setting."));
  return res.json();
}

export async function setOpenInAppWindow(enabled: boolean): Promise<AppSettings> {
  const res = await fetch(`${API_BASE}/api/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ open_in_app_window: enabled }),
  });
  if (!res.ok) throw new Error(await readError(res, "Could not save the setting."));
  return res.json();
}
