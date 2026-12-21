/**
 * Copy text, resolving to whether it worked.
 *
 * `navigator.clipboard` is missing outside secure contexts and can reject (permission, focus);
 * the old inline `navigator.clipboard?.writeText(...).then(...)` calls then did nothing at all or
 * left an unhandled rejection. Falls back to a hidden textarea + `execCommand("copy")`.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to the legacy path
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}
